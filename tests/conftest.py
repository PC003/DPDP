"""Keep gateway tests isolated from the local audit database."""

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def audit_path(tmp_path):
    original = main.app.state.audit_path
    main.app.state.audit_path = tmp_path / "var" / "audit.sqlite3"
    try:
        yield main.app.state.audit_path
    finally:
        main.app.state.audit_path = original


@pytest.fixture
def client(audit_path):
    with TestClient(main.app) as client:
        yield client
