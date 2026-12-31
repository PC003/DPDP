"""Trace public chat requests into a fresh, private SQLite database per test."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app import main
from app.storage import audit


def saved_event(path, response):
    assert response.headers["x-audit-status"] == "stored"
    key = response.headers["x-request-id"]
    with audit.audit_connection(path) as db:
        row = db.execute("SELECT * FROM audit_events WHERE request_id = ?", (key,)).fetchone()
        counts = db.execute(
            "SELECT entity_type, count FROM audit_redaction_counts WHERE request_id = ?", (key,)
        )
        assert row["status_code"] == response.status_code
        assert row["destination"] == "mock-llm"
        assert row["latency_ms"] >= 0
        return row, dict(counts.fetchall())


def test_audit_survives_restart_and_excludes_content(audit_path):
    with TestClient(main.app) as client:
        response = client.post(
            "/v1/chat?debug=query-secret",
            headers={"Authorization": "Bearer key-secret", "X-Request-ID": "untrusted-id"},
            json={"message": "Refund for sample-user, फोन ९८७६५४३२१०, UPI asha@demo"},
        )
    assert response.status_code == 200
    assert response.json()["request_id"] == response.headers["x-request-id"]
    with TestClient(main.app):
        event, counts = saved_event(audit_path, response)
        assert UUID(event["request_id"]).version == 4
        assert event["policy"] == "payments"
        assert counts == {"PHONE": 1, "UPI": 1}

    raw = audit_path.read_bytes()
    for value in ("query-secret", "key-secret", "untrusted-id", "sample-user", "९८७६५४३२१०",
                  "9876543210", "asha@demo", response.json()["redacted_text"], response.json()["reply"]):
        assert value.encode() not in raw


@pytest.mark.parametrize("stream", [False, True])
def test_completion_stores_one_event_for_all_turns(client, audit_path, stream):
    response = client.post("/v1/chat/completions", headers={"X-Privacy-Policy": "strict"}, json={
        "model": "dpdp-mock", "stream": stream, "messages": [
            {"role": "assistant", "content": "UPI asha@demo"},
            {"role": "user", "content": "UPI asha@demo, OTP १२३४५६"},
        ],
    })
    assert response.status_code == 200
    event, counts = saved_event(audit_path, response)
    assert event["policy"] == "strict" and counts == {"UPI": 2, "OTP": 1}
    with audit.audit_connection(audit_path) as db:
        assert db.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 1


@pytest.mark.parametrize(("path", "status"), [("/v1/chat", 422), ("/v1/chat/completions", 400)])
def test_validation_failure_has_no_untrusted_policy_or_counts(client, audit_path, path, status):
    response = client.post(path, json={"policy": "asha@demo"})
    assert response.status_code == status
    event, counts = saved_event(audit_path, response)
    assert event["policy"] is None and counts == {}
    assert b"asha@demo" not in audit_path.read_bytes()


@pytest.mark.parametrize("status", [502, 503, 504])
def test_record_failure_at_each_stage(client, audit_path, monkeypatch, status):
    def broken_redactor(*args, **kwargs):
        raise RuntimeError("private diagnostic")

    async def broken_provider(result):
        if status == 504:
            raise TimeoutError
        raise RuntimeError("private diagnostic")

    if status == 503:
        monkeypatch.setattr(main, "redact", broken_redactor)
    else:
        monkeypatch.setattr(main, "forward_to_mock", broken_provider)
    response = client.post("/v1/chat", json={"message": "UPI asha@demo"})
    assert response.status_code == status
    event, counts = saved_event(audit_path, response)
    assert event["policy"] == "payments"
    assert counts == ({} if status == 503 else {"UPI": 1})
    assert b"private diagnostic" not in audit_path.read_bytes()


def test_unexpected_error_has_safe_audit_and_response(client, audit_path, monkeypatch, caplog):
    def broken_response(**kwargs):
        raise RuntimeError("private diagnostic")

    monkeypatch.setattr(main, "ChatResponse", broken_response)
    response = client.post("/v1/chat", json={"message": "UPI asha@demo"})
    assert response.status_code == 500
    assert saved_event(audit_path, response)[1] == {"UPI": 1}
    assert "private diagnostic" not in response.text + caplog.text


def test_write_failure_keeps_reply_and_reports_missing_audit(client, audit_path, monkeypatch, caplog):
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError("private diagnostic")

    monkeypatch.setattr(audit, "record_event", unavailable)
    response = client.post("/v1/chat", json={"message": "Refund for asha@demo"})
    assert response.status_code == 200 and "refund" in response.json()["reply"]
    assert response.headers["x-audit-status"] == "unavailable"
    assert "audit_write_failed" in caplog.text and response.headers["x-request-id"] in caplog.text
    assert "private diagnostic" not in response.text + caplog.text
    assert "asha@demo" not in caplog.text
    with audit.audit_connection(audit_path) as db:
        assert db.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 0


def test_other_routes_are_excluded(client, audit_path):
    for path in ("/", "/health", "/v1/models", "/openapi.json"):
        assert "x-audit-status" not in client.get(path).headers
    assert client.post("/unknown").status_code == 404
    with audit.audit_connection(audit_path) as db:
        assert db.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 0


def test_concurrent_requests_keep_their_own_counts(client, audit_path):
    def send(i):
        return client.post("/v1/chat", json={"message": "UPI asha@demo " * i or "Refund"})

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(send, range(8)))
    assert len({r.headers["x-request-id"] for r in responses}) == 8
    for i, response in enumerate(responses):
        assert response.status_code == 200
        assert saved_event(audit_path, response)[1] == ({"UPI": i} if i else {})
