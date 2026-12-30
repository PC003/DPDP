"""Format one mock reply for regular or streaming Chat Completions clients."""

import json
from time import time
from uuid import UUID

from fastapi.responses import JSONResponse, StreamingResponse

from app.models.completions import ModelName


def completion_error(status: int, message: str, code: str) -> JSONResponse:
    kind = "invalid_request_error" if status == 400 else "server_error"
    return JSONResponse(status_code=status, content={
        "error": {"message": message, "type": kind, "param": None, "code": code},
    })


def completion_response(request_id: UUID, model: ModelName, reply: str, stream: bool):
    common = {"id": f"chatcmpl-{request_id.hex}", "created": int(time()), "model": model}
    choice = {"index": 0, "logprobs": None}
    if not stream:
        return JSONResponse({
            **common, "object": "chat.completion",
            "choices": [{**choice, "message": {"role": "assistant", "content": reply},
                         "finish_reason": "stop"}],
        })

    def chunk(delta: dict, finish: str | None = None) -> str:
        event = {
            **common, "object": "chat.completion.chunk",
            "choices": [{**choice, "delta": delta, "finish_reason": finish}],
        }
        return f"data: {json.dumps(event)}\n\n"

    async def events():
        # Buffer the mock reply first so upstream errors still get an HTTP status.
        yield chunk({"role": "assistant", "content": ""})
        for start in range(0, len(reply), 24):
            yield chunk({"content": reply[start:start + 24]})
        yield chunk({}, "stop")
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")
