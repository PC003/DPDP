"""Check the SDK contract and the exact payload that crosses the privacy boundary."""

import asyncio
import json
import logging
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from openai import AsyncOpenAI, BadRequestError

from app import main
from app.services import gateway, redactor


PATH = "/v1/chat/completions"


def chat(text="Refund pending", **options):
    return {"model": "dpdp-mock", "messages": [{"role": "user", "content": text}], **options}


@pytest.fixture
def client():
    with TestClient(main.app) as client:
        yield client


@pytest.fixture
def received(monkeypatch):
    calls = []
    spy = FastAPI()

    @spy.post("/generate/chat")
    async def capture(request: Request):
        calls.append((await request.json(), request.headers, request.url.query))
        return {"reply": "Synthetic answer"}

    monkeypatch.setattr(gateway, "mock_llm", spy)
    return calls


def test_sdk_model_discovery_regular_streaming_and_error():
    async def exercise():
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), trust_env=False)
        async with AsyncOpenAI(
            api_key="local-demo", base_url="http://gateway.test/v1",
            http_client=http, max_retries=0,
        ) as sdk:
            assert [model.id for model in (await sdk.models.list()).data] == ["dpdp-mock"]
            payload = chat("मेरा रिफंड वापस कब आएगा? asha@demo", temperature=0, max_tokens=100)
            result = await sdk.chat.completions.create(**payload)
            assert result.object == "chat.completion"
            assert result.model == "dpdp-mock" and result.created > 0
            assert result.id == f"chatcmpl-{UUID(result._request_id).hex}"
            choice = result.choices[0]
            assert choice.finish_reason == "stop" and choice.message.role == "assistant"
            assert "refund" in choice.message.content and "asha@demo" not in choice.message.content
            stream = await sdk.chat.completions.create(**payload, stream=True)
            chunks = [chunk async for chunk in stream]
            assert len({c.id for c in chunks}) == 1 and chunks[0].id != result.id
            assert all(c.object == "chat.completion.chunk" for c in chunks)
            assert chunks[0].choices[0].delta.role == "assistant"
            assert chunks[-1].choices[0].finish_reason == "stop"
            assert "".join(c.choices[0].delta.content or "" for c in chunks) == choice.message.content
            with pytest.raises(BadRequestError) as error:
                await sdk.chat.completions.create(**chat(model="unknown"))
            assert error.value.code == "invalid_request"

    asyncio.run(exercise())


def test_all_roles_and_split_parts_are_redacted_before_forwarding(client, received, caplog):
    caplog.set_level(logging.INFO, logger=main.audit.name)
    payload = chat(messages=[
        {"role": "system", "content": "Order 9876543210"},
        {"role": "developer", "content": "UPI asha@demo"},
        {"role": "assistant", "content": "OTP ००४३२१"},
        {"role": "user", "content": [
            {"type": "text", "text": "मेरा फोन ९८७६५"},
            {"type": "text", "text": "४३२१०, refund pending."},
        ]},
    ], top_p=1, max_completion_tokens=100)
    response = client.post(PATH + "?debug=1", json=payload, headers={
        "Authorization": "Bearer local-secret", "X-Request-ID": "untrusted",
    })
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    (body, headers, query), = received
    assert body == {"messages": [
        {"role": "system", "content": "Order [PHONE]"},
        {"role": "developer", "content": "UPI [UPI]"},
        {"role": "assistant", "content": "OTP [OTP]"},
        {"role": "user", "content": "मेरा फोन [PHONE], refund pending."},
    ]}
    assert not query and "authorization" not in headers and "x-request-id" not in headers
    request_id = response.headers["x-request-id"]
    assert UUID(request_id).version == 4
    assert [json.loads(r.message) for r in caplog.records if r.name == main.audit.name] == [{
        "request_id": request_id, "destination": "mock-llm", "policy": "payments",
        "status": 200, "redaction_counts": {"PHONE": 2, "UPI": 1, "OTP": 1},
    }]
    for value in ("9876543210", "asha@demo", "००४३२१", "९८७६५", "local-secret"):
        assert value not in caplog.text + response.text


def test_strict_stream_and_request_isolation(client, received):
    message = "Order 9876543210"
    client.post(PATH, json=chat("Phone 9876543210"))
    client.post(PATH, json=chat(message))
    response = client.post(PATH, json=chat(message, stream=True), headers={"X-Privacy-Policy": "strict"})
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text.endswith("data: [DONE]\n\n")
    assert [body["messages"][0]["content"] for body, _, _ in received] == [
        "Phone [PHONE]", message, "Order [ORDER_ID]",
    ]


@pytest.mark.parametrize("payload", [
    chat("   "), chat("a" * 4001), chat(messages=[]),
    chat(messages=chat()["messages"] * 33),
    chat(messages=chat("a" * 4000)["messages"] * 5),
    chat(messages=[{"role": "tool", "content": "asha@demo"}]),
    chat(messages=[{"role": "user", "content": "Hello", "name": "asha@demo"}]),
    chat([{"type": "image_url", "image_url": {"url": "asha@demo"}}]),
    chat([{"type": "text", "text": "Hello", "extra": "asha@demo"}]),
    chat(metadata={"key": "asha@demo"}), chat(tools=[]), chat(stream="true"),
    chat(max_tokens=2, max_completion_tokens=5), chat(model="asha@demo"),
])
def test_unsupported_payload_is_rejected_without_echo(client, received, payload):
    response = client.post(PATH, json=payload)
    assert response.status_code == 400 and not received
    assert response.json()["error"]["type"] == "invalid_request_error"
    assert "asha@demo" not in response.text


def test_invalid_policy_and_malformed_json(client, received):
    bad_policy = client.post(PATH, json=chat("asha@demo"), headers={"X-Privacy-Policy": "off"})
    malformed = client.post(PATH, content='{"model":"asha@demo"', headers={"Content-Type": "application/json"})
    for response in (bad_policy, malformed):
        assert response.status_code == 400 and "asha@demo" not in response.text
        assert response.json()["error"]["code"] == "invalid_request"
    assert not received


def test_later_detection_failure_stops_entire_chat(client, received, monkeypatch, caplog):
    detect = redactor.detect_entities

    def fail_second(text, **kwargs):
        if text == "asha@demo":
            raise ValueError(text)
        return detect(text, **kwargs)

    monkeypatch.setattr(redactor, "detect_entities", fail_second)
    payload = chat(messages=chat()["messages"] + chat("asha@demo")["messages"], stream=True)
    response = client.post(PATH, json=payload)
    assert response.status_code == 503 and not received
    assert response.json()["error"]["code"] == "redaction_failed"
    assert "asha@demo" not in response.text + caplog.text


@pytest.mark.parametrize("status", [502, 504])
def test_mock_failure_precedes_stream_headers(client, monkeypatch, caplog, status):
    upstream = FastAPI()

    @upstream.post("/generate/chat")
    async def fail():
        if status == 504:
            await asyncio.sleep(1)
        return {"unexpected": "private diagnostic"}

    monkeypatch.setattr(gateway, "mock_llm", upstream)
    monkeypatch.setattr(gateway, "TIMEOUT_SECONDS", 0.05)
    response = client.post(PATH, json=chat("asha@demo", stream=True))
    assert response.status_code == status and response.json()["error"]["type"] == "server_error"
    assert "private diagnostic" not in response.text + caplog.text
    assert "asha@demo" not in response.text + caplog.text
