"""Exercise the complete public route and inspect the mock's HTTP boundary."""

import asyncio
import json
import logging
from uuid import UUID

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app import main
from app.services import gateway


@pytest.fixture
def client():
    with TestClient(main.app) as client:
        yield client


@pytest.fixture
def received(monkeypatch):
    calls = []
    spy = FastAPI()

    @spy.post("/generate")
    async def generate(request: Request):
        calls.append((await request.json(), request.headers, request.url.query))
        return {"reply": "Synthetic reply"}

    monkeypatch.setattr(gateway, "mock_llm", spy)
    return calls


def test_demo_and_health_are_public_but_mock_route_is_private(client):
    assert "Send to mock" in client.get("/").text
    assert client.get("/health").json() == {"status": "ok", "destination": "mock-llm"}
    assert client.post("/generate", json={"message": "hello"}).status_code == 404
    assert set(client.get("/openapi.json").json()["paths"]) == {
        "/health", "/v1/chat", "/v1/chat/completions", "/v1/models",
    }


def test_only_redacted_text_crosses_boundary(client, received, caplog):
    caplog.set_level(logging.INFO, logger=main.audit.name)
    message = "मेरा फोन ९८७६५४३२१०, UPI asha@demo, OTP ००४३२१. Call 9876543210"
    response = client.post(
        "/v1/chat?debug=client-only", json={"message": message},
        headers={"Authorization": "Bearer synthetic", "X-Request-ID": "untrusted"},
    )
    assert response.status_code == 200
    data = response.json()
    request_id = data["request_id"]
    assert UUID(request_id).version == 4
    assert request_id == response.headers["x-request-id"]
    assert response.headers["cache-control"] == "no-store"
    assert data["policy"] == "payments" and data["reply"] == "Synthetic reply"
    assert data["destination"] == "mock-llm"
    expected = "मेरा फोन [PHONE], UPI [UPI], OTP [OTP]. Call [PHONE]"
    assert data["redacted_text"] == expected
    (body, headers, query), = received
    assert body == {"message": expected}
    assert not query and "authorization" not in headers and "x-request-id" not in headers
    assert data["redaction_counts"] == {"PHONE": 2, "UPI": 1, "OTP": 1}
    events = [json.loads(r.message) for r in caplog.records if r.name == main.audit.name]
    assert events == [{
        "request_id": request_id, "destination": "mock-llm", "status": 200,
        "redaction_counts": data["redaction_counts"], "policy": "payments",
    }]
    for value in ("९८७६५४३२१०", "asha@demo", "००४३२१", "9876543210"):
        assert value not in response.text and value not in caplog.text


def test_real_mock_and_profiles_are_isolated_across_requests(client):
    message = "Order 9876543210, IFSC DEMO0AB1234, refund pending."
    normal = client.post("/v1/chat", json={"message": message}).json()
    strict = client.post("/v1/chat", json={"message": message, "policy": "strict"}).json()
    assert normal["redacted_text"] == message and normal["redaction_counts"] == {}
    assert strict["redacted_text"] == "Order [ORDER_ID], IFSC [IFSC], refund pending."
    assert strict["redaction_counts"] == {"ORDER_ID": 1, "IFSC": 1}
    assert strict["request_id"] != normal["request_id"]
    assert "refund" in strict["reply"] == normal["reply"]
    otp = client.post("/v1/chat", json={"message": "OTP 123456"}).json()
    assert "OTP" in otp["reply"] and "123456" not in otp["reply"]


@pytest.mark.parametrize("body", [
    {}, {"message": "  \n"}, {"message": 9876543210}, {"message": "x" * 4001},
    {"message": "asha@demo", "policy": "off"},
    {"message": "asha@demo", "destination": "https://example.com"},
    {"message": "asha@demo", "actions": {"PHONE": "PRESERVE"}},
])
def test_invalid_input_never_reaches_mock_or_echoes_values(client, received, body):
    response = client.post("/v1/chat", json=body)
    assert response.status_code == 422 and not received
    assert response.json()["request_id"] == response.headers["x-request-id"]
    assert "asha@demo" not in response.text and "9876543210" not in response.text


def test_malformed_json_omits_body_from_validation_errors(client, received):
    response = client.post("/v1/chat", content='{"message":"asha@demo"',
                           headers={"content-type": "application/json"})
    assert response.status_code == 422 and not received
    assert "asha@demo" not in response.text


def test_redaction_failure_stops_forwarding(client, received, monkeypatch, caplog):
    def broken_redactor(message, *, policy):
        raise RuntimeError(message)

    monkeypatch.setattr(main, "redact", broken_redactor)
    response = client.post("/v1/chat", json={"message": "asha@demo"})
    assert response.status_code == 503 and not received
    assert "asha@demo" not in response.text + caplog.text


@pytest.mark.parametrize(("failure", "status"), [
    ("error", 502), ("invalid", 502), ("timeout", 504),
])
def test_provider_failure_returns_safe_error(client, monkeypatch, caplog, failure, status):
    upstream = FastAPI()

    @upstream.post("/generate")
    async def fail():
        if failure == "timeout":
            await asyncio.sleep(1)
        if failure == "error":
            return JSONResponse({"detail": "private diagnostic"}, status_code=500)
        return {"unexpected": "private diagnostic"}

    monkeypatch.setattr(gateway, "mock_llm", upstream)
    if failure == "timeout":
        monkeypatch.setattr(gateway, "TIMEOUT_SECONDS", 0.01)
    response = client.post("/v1/chat", json={"message": "asha@demo"})
    assert response.status_code == status and "x-request-id" in response.headers
    assert "private diagnostic" not in response.text + caplog.text
    assert "asha@demo" not in response.text + caplog.text
