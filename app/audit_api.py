"""Protected local audit management. All routes share one admin credential."""

import os
from secrets import compare_digest

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import UUID4, BaseModel

from app.storage import audit


class AuditEvent(BaseModel):
    request_id: UUID4
    created_at: str
    destination: str
    policy: str | None
    status_code: int
    latency_ms: int
    redaction_counts: dict[str, int]


class AuditPage(BaseModel):
    items: list[AuditEvent]
    total: int
    limit: int
    offset: int


class DeletionReceipt(BaseModel):
    request_id: UUID4
    deleted_events: int
    deleted_count_rows: int


bearer = HTTPBearer(scheme_name="AuditToken", auto_error=False)


async def require_audit_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> None:
    expected = os.environ.get("DPDP_AUDIT_TOKEN", "")
    if not expected.strip():
        raise HTTPException(503, "Audit access is disabled.")
    if credentials is None or not compare_digest(credentials.credentials.encode(), expected.encode()):
        raise HTTPException(401, "Valid audit token required.", headers={"WWW-Authenticate": "Bearer"})


router = APIRouter(
    prefix="/v1/audit", tags=["Audit"], dependencies=[Depends(require_audit_token)],
    responses={401: {"description": "Authentication required"},
               503: {"description": "Audit access or storage unavailable"}},
)


@router.get("")
def list_audit_events(
    request: Request, limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=2**63 - 1),
) -> AuditPage:
    """Return the most recent events first, with all counts for each request."""
    items, total = audit.list_events(request.app.state.audit_path, limit=limit, offset=offset)
    return AuditPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/{request_id}")
def get_audit_event(request: Request, request_id: UUID4) -> AuditEvent:
    """Look up the original chat request's X-Request-ID."""
    event = audit.get_event(request.app.state.audit_path, str(request_id))
    if event is None:
        raise HTTPException(404, "Audit event not found.")
    return AuditEvent(**event)


@router.delete("/{request_id}")
def delete_audit_event(request: Request, request_id: UUID4) -> DeletionReceipt:
    """Delete one local audit event and its count rows. Terminal logs remain separate."""
    removed = audit.delete_event(request.app.state.audit_path, str(request_id))
    if removed is None:
        raise HTTPException(404, "Audit event not found.")
    return DeletionReceipt(request_id=request_id, deleted_events=1, deleted_count_rows=removed)
