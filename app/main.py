"""Local FastAPI privacy gateway for synthetic support messages."""

import asyncio
import json
import logging
import sqlite3
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter_ns
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from app.audit_api import router as audit_router
from app.completions import completion_error, completion_response
from app.models.completions import CompletionRequest
from app.models.gateway import ChatRequest, ChatResponse
from app.policy import PrivacyPolicy
from app.services.gateway import DESTINATION, forward_conversation, forward_to_mock
from app.services.redactor import redact, redact_conversation
from app.storage import audit as audit_store


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(audit_store.initialize_database, app.state.audit_path)
    yield


app = FastAPI(title="DPDP Shield", version="1.0", description="Local demo. Use synthetic text only.",
              lifespan=lifespan)
app.state.audit_path = audit_store.DEFAULT_PATH
app.include_router(audit_router)
policies = {name: PrivacyPolicy.from_profile(name) for name in ("payments", "strict")}
audit = logging.getLogger("uvicorn.error.dpdp.audit")
COMPLETIONS_PATH = "/v1/chat/completions"


@app.middleware("http")
async def request_metadata(request: Request, call_next):
    request.state.request_id = uuid4()
    is_chat = request.method == "POST" and request.url.path in {"/v1/chat", COMPLETIONS_PATH}
    started = perf_counter_ns()
    try:
        response = await call_next(request)
    except Exception:
        if not is_chat:
            raise
        # Never expose an unexpected exception or its input in a chat response.
        if request.url.path == COMPLETIONS_PATH:
            response = completion_error(500, "Gateway error.", "internal_error")
        else:
            response = JSONResponse(status_code=500, content={
                "detail": "Gateway error.", "request_id": str(request.state.request_id),
            })

    response.headers["X-Request-ID"] = str(request.state.request_id)
    response.headers["Cache-Control"] = "no-store"
    if is_chat:
        # Measure until response headers are ready, before SQLite and SSE delivery.
        latency_ms = (perf_counter_ns() - started) // 1_000_000
        # Never log bodies, request headers, query strings or exception messages.
        event = {
            "request_id": str(request.state.request_id),
            "destination": DESTINATION,
            "policy": getattr(request.state, "policy", None),
            "redaction_counts": getattr(request.state, "counts", {}),
            "status": response.status_code,
        }
        audit.info(json.dumps(event))
        try:
            await asyncio.to_thread(
                audit_store.record_event, request.app.state.audit_path, latency_ms=latency_ms, **event,
            )
        except Exception:
            # Forwarding may already have succeeded. Avoid a retry of the LLM call.
            audit.error(json.dumps({"request_id": event["request_id"], "error": "audit_write_failed"}))
            response.headers["X-Audit-Status"] = "unavailable"
        else:
            response.headers["X-Audit-Status"] = "stored"
    return response


@app.exception_handler(sqlite3.Error)
async def unavailable_storage(request: Request, exc: sqlite3.Error):
    return JSONResponse(status_code=503, content={"detail": "Audit storage unavailable."})


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    # FastAPI's default validation response can echo the submitted input.
    if request.url.path == "/v1/audit" or request.url.path.startswith("/v1/audit/"):
        return JSONResponse(status_code=422, content={
            "detail": "Use a UUIDv4 request ID, limit from 1 to 100 and a nonnegative offset.",
        })
    if request.url.path == COMPLETIONS_PATH:
        return completion_error(
            400, "Use dpdp-mock with 1–32 text messages, supported options and a valid policy.",
            "invalid_request",
        )
    return JSONResponse(status_code=422, content={
        "detail": "Send a nonblank message of up to 4000 characters and an optional payments or strict policy.",
        "request_id": str(request.state.request_id),
    })


@app.get("/", include_in_schema=False)
async def demo():
    return FileResponse(Path(__file__).with_name("demo.html"))


@app.get("/health")
async def health():
    return {"status": "ok", "destination": DESTINATION}


@app.post("/v1/chat")
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    """Redact a single synthetic support message before calling the private mock."""
    request.state.policy = body.policy
    try:
        result = await asyncio.to_thread(redact, body.message, policy=policies[body.policy])
    except Exception:
        # Never fall back to sending the original message.
        raise HTTPException(503, "Redaction unavailable. Message was not sent.") from None

    counts = {label: n for label, n in result.counts.items() if n}
    request.state.counts = counts
    try:
        reply = await forward_to_mock(result)
    except TimeoutError:
        raise HTTPException(504, "Mock LLM timed out.") from None
    except Exception:
        raise HTTPException(502, "Mock LLM unavailable.") from None

    return ChatResponse(
        request_id=request.state.request_id, destination=DESTINATION, policy=body.policy,
        redaction_counts=counts, redacted_text=result.redacted_text, reply=reply,
    )


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": [
        {"id": "dpdp-mock", "object": "model", "created": 0, "owned_by": "dpdp-shield"},
    ]}


@app.post(COMPLETIONS_PATH, responses={
    200: {"description": "Chat completion or buffered SSE chunks",
          "content": {"text/event-stream": {}}},
    400: {"description": "Invalid or unsupported chat input"},
    502: {"description": "Mock unavailable or invalid reply"},
    503: {"description": "Redaction failed before forwarding"},
    504: {"description": "Mock timeout"},
})
async def chat_completions(
    body: CompletionRequest, request: Request,
    x_privacy_policy: Literal["payments", "strict"] = Header(default="payments"),
):
    """OpenAI-compatible text chat with a local mock. Use synthetic messages only."""
    request.state.policy = x_privacy_policy
    try:
        results = await asyncio.to_thread(
            redact_conversation, [m.text for m in body.messages], policy=policies[x_privacy_policy],
        )
    except Exception:
        return completion_error(503, "Redaction unavailable. Chat was not sent.", "redaction_failed")

    counts = Counter()
    for result in results:
        counts.update(result.counts)
    request.state.counts = dict(+counts)  # Only include actual replacements.
    try:
        reply = await forward_conversation([m.role for m in body.messages], results)
    except TimeoutError:
        return completion_error(504, "Mock LLM timed out.", "upstream_timeout")
    except Exception:
        return completion_error(502, "Mock LLM unavailable.", "upstream_error")

    return completion_response(request.state.request_id, body.model, reply, body.stream)
