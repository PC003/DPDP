"""Exercise audit authorization, pagination and deletion through real chat requests."""

from uuid import uuid4

import pytest

from app.storage.audit import audit_connection


ROOT = "/v1/audit"
TOKEN = "synthetic-admin-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(autouse=True)
def configure_token(monkeypatch):
    monkeypatch.setenv("DPDP_AUDIT_TOKEN", TOKEN)


def submit(client, text):
    response = client.post("/v1/chat", json={"message": text})
    assert response.headers["x-audit-status"] == "stored"
    return response.headers["x-request-id"]


@pytest.mark.parametrize("method,suffix", [
    ("GET", ""), ("GET", "/{key}"), ("DELETE", "/{key}"),
])
def test_protection_applies_to_every_operation(client, method, suffix, monkeypatch):
    key = submit(client, "Refund")
    path = ROOT + suffix.format(key=key)
    for headers in ({}, {"Authorization": "Bearer local-demo"}, {"Authorization": f"Basic {TOKEN}"}):
        response = client.request(method, path, headers=headers, params={"token": TOKEN})
        assert response.status_code == 401 and response.headers["www-authenticate"] == "Bearer"
        assert TOKEN not in response.text and key not in response.text
    monkeypatch.delenv("DPDP_AUDIT_TOKEN")
    assert client.request(method, path, headers=AUTH).status_code == 503
    monkeypatch.setenv("DPDP_AUDIT_TOKEN", TOKEN)
    assert client.get(f"{ROOT}/{key}", headers=AUTH).status_code == 200


def test_single_record_returns_only_metadata(client, caplog):
    key = submit(client, "Refund for asha@demo, फोन ९८७६५४३२१०")
    response = client.get(f"{ROOT}/{key}", headers=AUTH)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "x-audit-status" not in response.headers
    event = response.json()
    assert event.pop("created_at").endswith("Z")
    assert event.pop("latency_ms") >= 0
    assert event == {
        "request_id": key, "status_code": 200, "destination": "mock-llm",
        "policy": "payments", "redaction_counts": {"PHONE": 1, "UPI": 1},
    }
    for value in (TOKEN, "asha@demo", "९८७६५४३२१०", "Refund"):
        assert value not in response.text + caplog.text


def test_page_counts_requests_and_breaks_timestamp_ties(client, audit_path):
    assert client.get(ROOT, headers=AUTH).json() == {
        "items": [], "total": 0, "offset": 0, "limit": 20,
    }
    keys = [submit(client, text) for text in ("UPI asha@demo, OTP 123456", "Refund")]
    rejected = client.post("/v1/chat/completions", json={})
    keys.append(rejected.headers["x-request-id"])
    with audit_connection(audit_path) as db:
        db.execute("UPDATE audit_events SET created_at = '2026-01-01T00:00:00.000Z'")
    items = []
    for offset in (0, 2, 4):
        page = client.get(ROOT, headers=AUTH, params={"limit": 2, "offset": offset}).json()
        assert page["limit"] == 2 and page["offset"] == offset and page["total"] == 3
        assert len(page["items"]) == len(keys[offset:offset + 2])
        items.extend(page["items"])
    assert [item["request_id"] for item in items] == sorted(keys, reverse=True)
    events = {item["request_id"]: item for item in items}
    assert events[keys[0]]["redaction_counts"] == {"UPI": 1, "OTP": 1}
    assert events[keys[1]]["redaction_counts"] == {}
    assert events[keys[2]]["policy"] is None and events[keys[2]]["status_code"] == 400


@pytest.mark.parametrize("suffix", [
    "?limit=0", "?limit=101", "?offset=-1", "?offset=9223372036854775808",
    "?limit=asha@demo", "/asha@demo",
])
def test_bad_input_is_rejected_without_echoing_it(client, suffix):
    response = client.get(ROOT + suffix, headers=AUTH)
    assert response.status_code == 422 and "asha@demo" not in response.text


@pytest.mark.parametrize("text,rows", [("Refund", 0), ("asha@demo asha@demo OTP 123456", 2)])
def test_delete_removes_only_one_event_and_its_child_rows(client, audit_path, text, rows):
    target = submit(client, text)
    other = submit(client, "UPI other@demo")
    path = f"{ROOT}/{target}"
    counts = client.get(path, headers=AUTH).json()["redaction_counts"]
    assert counts == ({"UPI": 2, "OTP": 1} if rows else {})
    deleted = client.delete(path, headers=AUTH)
    assert deleted.status_code == 200
    assert deleted.json() == {"request_id": target, "deleted_events": 1, "deleted_count_rows": rows}
    assert client.get(path, headers=AUTH).status_code == 404
    assert client.delete(path, headers=AUTH).status_code == 404
    assert client.delete(f"{ROOT}/{uuid4()}", headers=AUTH).status_code == 404
    assert client.delete(f"{ROOT}/invalid", headers=AUTH).status_code == 422
    assert client.delete(ROOT, headers=AUTH).status_code == 405
    with audit_connection(audit_path) as db:
        assert [row[0] for row in db.execute("SELECT request_id FROM audit_events")] == [other]
        assert [tuple(r) for r in db.execute("SELECT * FROM audit_redaction_counts")] == [
            (other, "UPI", 1),
        ]


def test_failed_cascade_rolls_back_and_hides_database_error(client, audit_path, caplog):
    key = submit(client, "UPI asha@demo")
    with audit_connection(audit_path) as db:
        db.execute("""CREATE TRIGGER fail_delete BEFORE DELETE ON audit_redaction_counts
                      BEGIN SELECT RAISE(ABORT, 'private diagnostic'); END""")
    path = f"{ROOT}/{key}"
    response = client.delete(path, headers=AUTH)
    assert response.status_code == 503
    assert "private diagnostic" not in response.text + caplog.text
    assert client.get(path, headers=AUTH).json()["redaction_counts"] == {"UPI": 1}
