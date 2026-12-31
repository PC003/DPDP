-- One row per gateway request. Policy is unknown for rejected input.
CREATE TABLE audit_events (
    request_id TEXT PRIMARY KEY CHECK (
        length(request_id) = 36
        AND request_id GLOB '????????-????-4???-[89ab]???-????????????'
        AND length(replace(request_id, '-', '')) = 32
        AND request_id NOT GLOB '*[^0-9a-f-]*'
    ),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        CHECK (strftime('%Y-%m-%dT%H:%M:%fZ', created_at) IS created_at),
    destination TEXT NOT NULL CHECK (destination = 'mock-llm'),
    policy TEXT CHECK (policy IN ('payments', 'strict')),
    status_code INTEGER NOT NULL CHECK (status_code BETWEEN 100 AND 599),
    latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0)
) STRICT;

-- Stable ordering for future pagination, including requests in the same millisecond.
CREATE INDEX audit_events_recent ON audit_events (created_at DESC, request_id DESC);

-- Store each nonzero count once. A request without masks has no child rows.
CREATE TABLE audit_redaction_counts (
    request_id TEXT NOT NULL REFERENCES audit_events(request_id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL CHECK (entity_type IN (
        'PHONE', 'UPI', 'ORDER_ID', 'TRANSACTION_ID', 'AADHAAR', 'PAN', 'GSTIN',
        'IFSC', 'EMAIL', 'BANK_ACCOUNT', 'PASSPORT', 'VOTER_ID', 'CREDIT_CARD', 'OTP'
    )),
    count INTEGER NOT NULL CHECK (count > 0),
    PRIMARY KEY (request_id, entity_type)
) STRICT;

PRAGMA user_version = 1;
