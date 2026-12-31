"""Exercise the SQLite schema only in temporary databases."""

import sqlite3
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.registry import REGISTRY
from app.services.gateway import DESTINATION
from app.storage.audit import audit_connection, initialize_database, record_event


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "var" / "audit.sqlite3"
    initialize_database(path)
    return path


def insert_event(db, *, request_id=None, destination=DESTINATION, policy="payments",
                 status_code=200, latency_ms=12):
    key = str(uuid4()) if request_id is None else request_id
    db.execute(
        """INSERT INTO audit_events (request_id, destination, policy, status_code, latency_ms)
           VALUES (?, ?, ?, ?, ?)""",
        (key, destination, policy, status_code, latency_ms),
    )
    return key


def test_init_preserves_metadata_without_message_columns(database):
    with audit_connection(database) as db:
        key = insert_event(db, policy=None, status_code=422)

    initialize_database(database)
    with audit_connection(database) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        row = db.execute("SELECT * FROM audit_events").fetchone()
        assert set(row.keys()) == {
            "request_id", "created_at", "destination", "policy", "status_code", "latency_ms",
        }
        assert row["request_id"] == key and row["policy"] is None
        assert datetime.fromisoformat(row["created_at"]).utcoffset() == timedelta(0)
        assert db.execute("SELECT * FROM audit_redaction_counts").fetchall() == []
        assert {r["name"] for r in db.execute("PRAGMA table_info(audit_redaction_counts)")} == {
            "request_id", "entity_type", "count",
        }


def test_registered_counts_follow_only_their_parent(database):
    with audit_connection(database) as db:
        first = insert_event(db, policy="strict")
        second = insert_event(db)
        db.executemany("INSERT INTO audit_redaction_counts VALUES (?, ?, 1)",
                       [(first, label) for label in REGISTRY])
        db.execute("INSERT INTO audit_redaction_counts VALUES (?, 'UPI', 2)", (second,))

    with audit_connection(database) as db:
        db.execute("DELETE FROM audit_events WHERE request_id = ?", (first,))
        rows = db.execute("SELECT * FROM audit_redaction_counts").fetchall()
        assert [tuple(r) for r in rows] == [(second, "UPI", 2)]
        assert db.execute("SELECT request_id FROM audit_events").fetchone()[0] == second


@pytest.mark.parametrize("invalid", [
    {"request_id": "asha@demo"}, {"destination": "https://example.com"},
    {"policy": "off"}, {"status_code": 99}, {"status_code": 600}, {"latency_ms": -1},
])
def test_reject_invalid_event(database, invalid):
    with audit_connection(database) as db, pytest.raises(sqlite3.IntegrityError):
        insert_event(db, **invalid)


@pytest.mark.parametrize(("label", "count"), [
    ("asha@demo", 1), ("PHONE", "raw message"), ("OTP", 0), ("UPI", -1), ("PAN", 1.5),
])
def test_invalid_count_rolls_back_entire_event(database, label, count):
    with pytest.raises(sqlite3.IntegrityError):
        record_event(
            database, request_id=str(uuid4()), destination=DESTINATION, policy="payments",
            status=200, latency_ms=12, redaction_counts={"EMAIL": 1, label: count},
        )
    with audit_connection(database) as db:
        assert db.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM audit_redaction_counts").fetchone()[0] == 0


def test_reject_duplicate_events_duplicate_counts_and_orphans(database):
    with audit_connection(database) as db:
        key = insert_event(db)
        with pytest.raises(sqlite3.IntegrityError):
            insert_event(db, request_id=key)
        sql = "INSERT INTO audit_redaction_counts VALUES (?, 'PHONE', 1)"
        db.execute(sql, (key,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql, (key,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql, (str(uuid4()),))


def test_unknown_schema_is_not_overwritten(database):
    with audit_connection(database) as db:
        db.execute("PRAGMA user_version = 2")
    with pytest.raises(RuntimeError, match="Unsupported audit schema"):
        initialize_database(database)
    with audit_connection(database) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
