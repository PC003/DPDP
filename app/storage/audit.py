"""SQLite setup, transactional writes and request-level audit operations."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


DEFAULT_PATH = Path(__file__).resolve().parents[2] / "var" / "audit.sqlite3"
SCHEMA = Path(__file__).with_name("schema.sql")


@contextmanager
def audit_connection(path: Path = DEFAULT_PATH) -> Iterator[sqlite3.Connection]:
    """Commit on success, roll back on error and always close the connection."""
    # Only initialize_database should create a file.
    uri = path.resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, autocommit=True)) as db:
        # SQLite requires foreign keys to be enabled before starting a transaction.
        db.execute("PRAGMA foreign_keys = ON")
        db.row_factory = sqlite3.Row
        db.autocommit = False
        with db:
            yield db


def initialize_database(path: Path = DEFAULT_PATH) -> None:
    """Create the initial schema once, preserving rows on subsequent runs."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600)
    with audit_connection(path) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            db.executescript(SCHEMA.read_text(encoding="utf-8"))
        elif version != 1:
            raise RuntimeError(f"Unsupported audit schema version {version}.")


def record_event(
    path: Path, *, request_id: str, destination: str, policy: str | None,
    status: int, latency_ms: int, redaction_counts: dict[str, int],
) -> None:
    """Save one request and all its counts in the same transaction."""
    with audit_connection(path) as db:
        db.execute(
            """INSERT INTO audit_events
               (request_id, destination, policy, status_code, latency_ms)
               VALUES (?, ?, ?, ?, ?)""",
            (request_id, destination, policy, status, latency_ms),
        )
        db.executemany(
            """INSERT INTO audit_redaction_counts (request_id, entity_type, count)
               VALUES (?, ?, ?)""",
            [(request_id, label, count) for label, count in redaction_counts.items()],
        )


# Aggregate per request so multiple entity types never split across pages.
# SQLite returns an empty JSON object for events without replacements.
_EVENT_SELECT = """
    SELECT e.request_id, e.created_at, e.destination, e.policy, e.status_code, e.latency_ms,
           (SELECT json_group_object(c.entity_type, c.count)
              FROM audit_redaction_counts AS c
             WHERE c.request_id = e.request_id) AS redaction_counts
      FROM audit_events AS e
"""


def _event(row: sqlite3.Row) -> dict:
    return {**row, "redaction_counts": json.loads(row["redaction_counts"])}


def list_events(path: Path, *, limit: int, offset: int) -> tuple[list[dict], int]:
    """Count and read a page in the same SQLite snapshot."""
    with audit_connection(path) as db:
        total = db.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
        rows = db.execute(
            _EVENT_SELECT + " ORDER BY e.created_at DESC, e.request_id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [_event(row) for row in rows], total


def get_event(path: Path, request_id: str) -> dict | None:
    with audit_connection(path) as db:
        row = db.execute(_EVENT_SELECT + " WHERE e.request_id = ?", (request_id,)).fetchone()
        return _event(row) if row else None


def delete_event(path: Path, request_id: str) -> int | None:
    """Return the number of cascaded count rows, or None if the event was absent."""
    with audit_connection(path) as db:
        deleted = db.execute("DELETE FROM audit_events WHERE request_id = ?", (request_id,))
        if deleted.rowcount == 0:
            return None
        # This fresh connection only changes the parent row and its FK children.
        return db.total_changes - deleted.rowcount


if __name__ == "__main__":
    initialize_database()
    print(f"Audit database ready at {DEFAULT_PATH}")
