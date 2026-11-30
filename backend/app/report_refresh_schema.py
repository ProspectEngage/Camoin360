"""Additive report execution schema. No provider work, seeds, or data rewrites."""
DDL = """
CREATE TABLE IF NOT EXISTS report_refresh_state (
    report_key TEXT PRIMARY KEY,
    organization_id BIGINT NOT NULL CHECK (organization_id > 0),
    module TEXT NOT NULL,
    report_type TEXT NOT NULL,
    parameters JSONB NOT NULL,
    data_scope TEXT NOT NULL,
    execution_id UUID NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running','succeeded','failed','timed_out','interrupted')),
    trigger TEXT NOT NULL CHECK (trigger IN ('manual','automatic','scheduled')),
    started_at TIMESTAMPTZ NOT NULL,
    deadline_at TIMESTAMPTZ NOT NULL,
    lease_expires_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ,
    last_success_at TIMESTAMPTZ,
    payload JSONB,
    error_code TEXT,
    requests_used INTEGER NOT NULL DEFAULT 0 CHECK (requests_used >= 0),
    request_limit INTEGER NOT NULL CHECK (request_limit > 0)
)
"""


def initialize_report_refresh_schema(connection):
    connection.execute(DDL)
    connection.execute("CREATE INDEX IF NOT EXISTS report_refresh_active ON report_refresh_state (lease_expires_at) WHERE status = 'running'")
