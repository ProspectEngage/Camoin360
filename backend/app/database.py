import json
from pathlib import Path
import os
import re
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from .application_users_schema import initialize_application_users_schema


DATABASE_URL = os.getenv("DATABASE_URL")

_initialized = False

_NAMED_PLACEHOLDER_PATTERN = re.compile(r":([a-zA-Z_][a-zA-Z0-9_]*)")


def _require_database_url() -> str:
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL environment variable is not set. Set it to a PostgreSQL "
            "connection string (Render provides this automatically in production; "
            "for local development, point it at a local PostgreSQL instance)."
        )
    return DATABASE_URL


def _connect(**kwargs):
    from .refresh_limits import current_budget
    budget = current_budget()
    if budget:
        remaining = budget.remaining()
        kwargs['connect_timeout'] = min(kwargs.get('connect_timeout', 2), 2)
        extra = f"-c statement_timeout={max(1, min(budget.limits.db_timeout_ms, int(remaining*1000)))} -c lock_timeout=1000"
        kwargs['options'] = (kwargs.get('options', '') + ' ' + extra).strip()
    if kwargs.get('options'):
        from psycopg.conninfo import conninfo_to_dict
        base = conninfo_to_dict(_require_database_url()).get('options', '')
        kwargs['options'] = (base + ' ' + kwargs['options']).strip()
    return psycopg.connect(_require_database_url(), row_factory=dict_row, **kwargs)


def _translate_placeholders(sql: str, parameters):
    """Translate sqlite-style '?' / ':name' placeholders to psycopg's '%s' / '%(name)s'."""
    if parameters is None:
        return sql
    if isinstance(parameters, dict):
        return _NAMED_PLACEHOLDER_PATTERN.sub(r"%(\1)s", sql)
    return sql.replace("?", "%s")


class _CompatConnection:
    """Wraps a psycopg connection so existing sqlite3-style call sites keep working:
    connection.execute(sql, params).fetchone()/.fetchall() with '?' / ':name' placeholders.
    """

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, parameters=None):
        from .refresh_limits import current_budget
        budget = current_budget()
        if budget:
            milliseconds = max(1, min(budget.limits.db_timeout_ms, int(budget.remaining()*1000)))
            if milliseconds < budget.limits.db_timeout_ms:
                self._connection.execute("SELECT set_config('statement_timeout', %s, true)", (str(min(milliseconds,2000)),))
        translated = _translate_placeholders(sql, parameters)
        if parameters is None:
            return self._connection.execute(translated)
        return self._connection.execute(translated, parameters)

    def executemany(self, sql, seq_of_parameters):
        seq_of_parameters = list(seq_of_parameters)
        if not seq_of_parameters:
            return
        from .refresh_limits import current_budget
        if current_budget():
            for parameters in seq_of_parameters:
                self.execute(sql, parameters)
            return
        translated = _translate_placeholders(sql, seq_of_parameters[0])
        cursor = self._connection.cursor()
        cursor.executemany(translated, seq_of_parameters)
        return cursor

    def commit(self):
        from .refresh_limits import current_budget
        budget=current_budget()
        if budget and self._connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            budget.remaining()
            if budget.owner:
                from .services.report_refresh_store import fence
                fence(self._connection,*budget.owner)
        self._connection.commit()

    def __getattr__(self, name):
        return getattr(self._connection, name)


def initialize_database(force: bool = False, **connection_options):
    global _initialized
    if _initialized and not force:
        return

    connection = _connect(**connection_options)
    wrapped = _CompatConnection(connection)
    try:
        from .report_refresh_schema import initialize_report_refresh_schema
        initialize_report_refresh_schema(wrapped)
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS organizations (
                id SERIAL PRIMARY KEY,
                dynamics_account_id TEXT NOT NULL UNIQUE,
                organization_name TEXT NOT NULL,
                city TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT '',
                user_count INTEGER NOT NULL DEFAULT 0,
                contract_expiration TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        wrapped.execute("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS number_of_users INTEGER CHECK (number_of_users >= 0)")
        wrapped.execute("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS usage_type TEXT CHECK (usage_type IN ('prospecting', 'bre', 'both'))")
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_organizations_name ON organizations (organization_name)"
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS client_users (
                id SERIAL PRIMARY KEY,
                organization_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE CASCADE
            )
            """
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_client_users_organization_id ON client_users (organization_id)"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_client_users_username ON client_users (username)"
        )
        initialize_application_users_schema(wrapped)
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS software_subscriptions (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '',
                department TEXT NOT NULL DEFAULT '',
                point_of_contact TEXT NOT NULL,
                assigned_users TEXT NOT NULL DEFAULT '',
                cost_2024_2025 DOUBLE PRECISION,
                cost_2025_2026 DOUBLE PRECISION,
                cost_2026_2027 DOUBLE PRECISION,
                billing_frequency TEXT NOT NULL DEFAULT '',
                renewal_date TEXT NOT NULL DEFAULT '',
                renewal_time_frame TEXT NOT NULL,
                vendor_rep TEXT NOT NULL DEFAULT '',
                subscribed_since TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        # Backfills columns for any pre-existing table created before these were added.
        # No-ops on a freshly created table since CREATE TABLE above already includes them.
        wrapped.execute(
            "ALTER TABLE software_subscriptions ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT ''"
        )
        wrapped.execute(
            "ALTER TABLE software_subscriptions ADD COLUMN IF NOT EXISTS department TEXT NOT NULL DEFAULT ''"
        )
        wrapped.execute(
            "ALTER TABLE software_subscriptions ADD COLUMN IF NOT EXISTS billing_frequency TEXT NOT NULL DEFAULT ''"
        )
        wrapped.execute(
            "ALTER TABLE software_subscriptions ADD COLUMN IF NOT EXISTS renewal_date TEXT NOT NULL DEFAULT ''"
        )
        wrapped.executemany(
            """
            UPDATE software_subscriptions
            SET category = ?,
                department = CASE WHEN department = '' THEN ? ELSE department END,
                billing_frequency = CASE WHEN billing_frequency = '' THEN ? ELSE billing_frequency END,
                renewal_date = CASE WHEN renewal_date = '' THEN ? ELSE renewal_date END
            WHERE name = ?
            """,
            [
                ("GIS / Mapping", "Operations", "Annual", "2026-07-01", "ArcGIS Online"),
                ("Labor Market Data", "Research", "Annual", "2026-09-01", "Lightcast Analyst"),
                ("Sales Intelligence", "Marketing", "Annual", "2027-03-01", "ZoomInfo"),
                ("Design Tools", "Marketing", "Annual", "2026-12-01", "Canva Teams"),
            ],
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_software_subscriptions_status ON software_subscriptions (status)"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_software_subscriptions_contact ON software_subscriptions (point_of_contact)"
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS account_enrichment_history (
                id UUID PRIMARY KEY,
                dynamics_account_id TEXT NOT NULL,
                account_name TEXT,
                account_created_on TIMESTAMPTZ,
                received_at TIMESTAMPTZ NOT NULL,
                started_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ,
                status TEXT CHECK (status IN (
                    'updated', 'no_match', 'no_updates_needed',
                    'skipped_already_attempted', 'skipped_credit_limit', 'failed'
                )),
                reason_code TEXT,
                error_category TEXT,
                error_message TEXT,
                provider TEXT NOT NULL DEFAULT 'seamless',
                provider_called BOOLEAN NOT NULL DEFAULT FALSE,
                provider_request_count INTEGER NOT NULL DEFAULT 0 CHECK (provider_request_count >= 0),
                fields_updated TEXT[] NOT NULL DEFAULT '{}',
                completion_uncertain BOOLEAN NOT NULL DEFAULT FALSE,
                CHECK (provider_called = (provider_request_count > 0)),
                CHECK ((completed_at IS NULL) = (status IS NULL))
            )
            """
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_enrichment_history_account ON account_enrichment_history (dynamics_account_id, received_at DESC)"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_enrichment_history_completed ON account_enrichment_history (completed_at DESC) WHERE completed_at IS NOT NULL"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_enrichment_history_open ON account_enrichment_history (received_at) WHERE completed_at IS NULL"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_enrichment_history_created ON account_enrichment_history (account_created_on DESC) WHERE account_created_on IS NOT NULL"
        )
        wrapped.execute(
            """CREATE TABLE IF NOT EXISTS maintenance_account_observations (
                dynamics_account_id TEXT PRIMARY KEY,
                account_name TEXT,
                dynamics_created_on TIMESTAMPTZ NOT NULL,
                enrichment_attempted BOOLEAN,
                enrichment_last_attempted_on TIMESTAMPTZ,
                first_observed_at TIMESTAMPTZ NOT NULL,
                last_observed_at TIMESTAMPTZ NOT NULL
            )"""
        )
        wrapped.execute("CREATE INDEX IF NOT EXISTS idx_maintenance_observed_created ON maintenance_account_observations (dynamics_created_on DESC, dynamics_account_id)")
        wrapped.execute("CREATE INDEX IF NOT EXISTS idx_maintenance_observed_seen ON maintenance_account_observations (last_observed_at DESC)")
        wrapped.execute("CREATE INDEX IF NOT EXISTS idx_maintenance_observed_attempted ON maintenance_account_observations (enrichment_attempted, dynamics_created_on DESC)")
        wrapped.execute(
            """CREATE TABLE IF NOT EXISTS maintenance_total_account_snapshot (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                value BIGINT NOT NULL CHECK (value >= 0),
                fetched_at TIMESTAMPTZ NOT NULL,
                source TEXT NOT NULL
            )"""
        )
        wrapped.execute(
            """CREATE TABLE IF NOT EXISTS maintenance_data_health_snapshot (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                average_score DOUBLE PRECISION CHECK (average_score BETWEEN 0 AND 100),
                score_sum BIGINT NOT NULL CHECK (score_sum >= 0),
                total_accounts BIGINT NOT NULL CHECK (total_accounts >= 0),
                scored_accounts BIGINT NOT NULL CHECK (scored_accounts >= 0),
                unscored_accounts BIGINT NOT NULL CHECK (unscored_accounts >= 0),
                poor_count BIGINT NOT NULL CHECK (poor_count >= 0),
                needs_enrichment_count BIGINT NOT NULL CHECK (needs_enrichment_count >= 0),
                good_count BIGINT NOT NULL CHECK (good_count >= 0),
                excellent_count BIGINT NOT NULL CHECK (excellent_count >= 0),
                classified_accounts BIGINT NOT NULL CHECK (classified_accounts >= 0),
                unclassified_accounts BIGINT NOT NULL CHECK (unclassified_accounts >= 0),
                fetched_at TIMESTAMPTZ NOT NULL,
                source TEXT NOT NULL,
                CHECK (total_accounts = scored_accounts + unscored_accounts),
                CHECK (classified_accounts = poor_count + needs_enrichment_count + good_count + excellent_count),
                CHECK (total_accounts = classified_accounts + unclassified_accounts)
            )"""
        )
        wrapped.execute(
            """CREATE TABLE IF NOT EXISTS maintenance_account_creation_counts (
                reporting_date DATE PRIMARY KEY,
                interval_start TIMESTAMPTZ NOT NULL,
                interval_end TIMESTAMPTZ NOT NULL,
                value BIGINT NOT NULL CHECK (value >= 0),
                fetched_at TIMESTAMPTZ NOT NULL,
                is_complete BOOLEAN NOT NULL,
                CHECK (interval_end >= interval_start)
            )"""
        )
        wrapped.execute(
            """CREATE TABLE IF NOT EXISTS maintenance_sync_state (
                sync_key TEXT PRIMARY KEY CHECK (sync_key IN ('discovery', 'total', 'counts')),
                tracking_started_at TIMESTAMPTZ NOT NULL,
                coverage_started_at TIMESTAMPTZ,
                watermark TIMESTAMPTZ,
                interval_start TIMESTAMPTZ,
                interval_end TIMESTAMPTZ,
                next_link TEXT,
                page_size INTEGER,
                status TEXT NOT NULL DEFAULT 'idle' CHECK (status IN ('idle', 'running', 'incomplete', 'error')),
                coverage_complete BOOLEAN NOT NULL DEFAULT FALSE,
                last_started_at TIMESTAMPTZ,
                last_finished_at TIMESTAMPTZ,
                last_succeeded_at TIMESTAMPTZ,
                last_error TEXT,
                last_error_at TIMESTAMPTZ,
                requests_last_refresh INTEGER NOT NULL DEFAULT 0,
                rows_last_refresh INTEGER NOT NULL DEFAULT 0
            )"""
        )
        # Add the new task to the existing state allowlist on already-deployed databases.
        wrapped.execute("""DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_constraint
                       WHERE conrelid = 'maintenance_sync_state'::regclass
                         AND conname = 'maintenance_sync_state_sync_key_check'
                         AND position('data_health' in pg_get_constraintdef(oid)) = 0) THEN
                ALTER TABLE maintenance_sync_state DROP CONSTRAINT maintenance_sync_state_sync_key_check;
                ALTER TABLE maintenance_sync_state ADD CONSTRAINT maintenance_sync_state_sync_key_check
                    CHECK (sync_key IN ('discovery', 'total', 'counts', 'data_health'));
            END IF;
        END $$""")

        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS account_data_quality_cache (
                accountid TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                address1_stateorprovince TEXT NOT NULL DEFAULT '',
                address1_country TEXT NOT NULL DEFAULT '',
                address1_city TEXT NOT NULL DEFAULT '',
                new_sector TEXT NOT NULL DEFAULT '',
                new_subsector TEXT NOT NULL DEFAULT '',
                new_naicstext TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                websiteurl TEXT NOT NULL DEFAULT '',
                telephone1 TEXT NOT NULL DEFAULT '',
                new_datasource TEXT NOT NULL DEFAULT '',
                new_employees TEXT NOT NULL DEFAULT '',
                missing_field_keys TEXT NOT NULL DEFAULT '',
                missing_fields_summary TEXT NOT NULL DEFAULT '',
                data_quality_score INTEGER NOT NULL DEFAULT 0,
                has_missing_quality_field INTEGER NOT NULL DEFAULT 0,
                search_text TEXT NOT NULL DEFAULT '',
                synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_account_quality_name ON account_data_quality_cache (LOWER(name))"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_account_quality_sector ON account_data_quality_cache (new_sector)"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_account_quality_country ON account_data_quality_cache (address1_country)"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_account_quality_state ON account_data_quality_cache (address1_stateorprovince)"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_account_quality_city ON account_data_quality_cache (address1_city)"
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS account_data_quality_sync (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                status TEXT NOT NULL DEFAULT 'idle',
                last_started_at TEXT,
                last_completed_at TEXT,
                last_error TEXT NOT NULL DEFAULT '',
                row_count INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        wrapped.execute(
            """
            INSERT INTO account_data_quality_sync (id, status, row_count)
            VALUES (1, 'idle', 0)
            ON CONFLICT (id) DO NOTHING
            """
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS marketing_metrics_cache (
                range_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'idle',
                last_started_at TEXT,
                last_completed_at TEXT,
                last_error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS newsletter_subscriber_snapshots (
                segment_definition_id TEXT NOT NULL,
                month_key TEXT NOT NULL,
                subscriber_count INTEGER NOT NULL CHECK (subscriber_count >= 0),
                captured_at TEXT NOT NULL,
                segment_name TEXT NOT NULL,
                PRIMARY KEY (segment_definition_id, month_key)
            )
            """
        )
        # Verified initial observation, not reconstructed subscriber history.
        baseline = json.loads((Path(__file__).parent / "data" / "newsletter_initial_snapshot.json").read_text())
        wrapped.execute(
            """INSERT INTO newsletter_subscriber_snapshots
               (segment_definition_id, month_key, subscriber_count, captured_at, segment_name)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (segment_definition_id, month_key) DO NOTHING""",
            (baseline["segment_definition_id"], baseline["month_key"], baseline["subscriber_count"],
             baseline["captured_at"], baseline["segment_name"]),
        )
        wrapped.execute(
            """CREATE TABLE IF NOT EXISTS newsletter_subscriber_observations (
                segment_definition_id TEXT NOT NULL,
                snapshot_key TEXT NOT NULL,
                subscriber_count INTEGER NOT NULL CHECK (subscriber_count >= 0),
                captured_at TEXT NOT NULL,
                segment_name TEXT NOT NULL,
                PRIMARY KEY (segment_definition_id, snapshot_key)
            )"""
        )
        # Preserve the initial observation and any previously recorded monthly history.
        wrapped.execute(
            """INSERT INTO newsletter_subscriber_observations
               (segment_definition_id, snapshot_key, subscriber_count, captured_at, segment_name)
               SELECT segment_definition_id, 'legacy:' || captured_at, subscriber_count, captured_at, segment_name
               FROM newsletter_subscriber_snapshots
               ON CONFLICT (segment_definition_id, snapshot_key) DO NOTHING"""
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS search_console_monthly_metrics (
                month_key TEXT PRIMARY KEY,
                clicks DOUBLE PRECISION NOT NULL DEFAULT 0,
                impressions DOUBLE PRECISION NOT NULL DEFAULT 0,
                ctr DOUBLE PRECISION NOT NULL DEFAULT 0,
                average_position DOUBLE PRECISION NOT NULL DEFAULT 0,
                data_through_date TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS search_console_sync (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                status TEXT NOT NULL DEFAULT 'idle',
                last_started_at TEXT,
                last_completed_at TEXT,
                last_error TEXT NOT NULL DEFAULT '',
                earliest_available_date TEXT,
                latest_available_date TEXT
            )
            """
        )
        wrapped.execute(
            """
            INSERT INTO search_console_sync (id, status)
            VALUES (1, 'idle')
            ON CONFLICT (id) DO NOTHING
            """
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS employee_productivity_cache (
                cache_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'idle',
                last_started_at TEXT,
                last_completed_at TEXT,
                last_error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS service_line_marketing_cache (
                cache_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'idle',
                last_started_at TEXT,
                last_completed_at TEXT,
                last_error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS quickbooks_connections (
                organization_key TEXT PRIMARY KEY,
                organization_id INTEGER NOT NULL DEFAULT 1,
                realm_id TEXT NOT NULL,
                company_name TEXT NOT NULL DEFAULT '',
                environment TEXT NOT NULL DEFAULT 'sandbox',
                access_token TEXT NOT NULL,
                refresh_token TEXT NOT NULL,
                access_token_expires_at TIMESTAMPTZ,
                refresh_token_expires_at TIMESTAMPTZ,
                status TEXT NOT NULL DEFAULT 'connected',
                connected_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                connected_by_email TEXT NOT NULL DEFAULT '',
                disconnected_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        wrapped.execute(
            "ALTER TABLE quickbooks_connections ADD COLUMN IF NOT EXISTS organization_id INTEGER NOT NULL DEFAULT 1"
        )
        wrapped.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_quickbooks_connections_organization_id ON quickbooks_connections (organization_id)"
        )
        wrapped.execute(
            """
            CREATE TABLE IF NOT EXISTS quickbooks_oauth_states (
                state TEXT PRIMARY KEY,
                organization_key TEXT NOT NULL,
                organization_id INTEGER NOT NULL DEFAULT 1,
                user_email TEXT NOT NULL,
                environment TEXT NOT NULL DEFAULT 'sandbox',
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMPTZ NOT NULL,
                consumed_at TIMESTAMPTZ
            )
            """
        )
        wrapped.execute(
            "ALTER TABLE quickbooks_oauth_states ADD COLUMN IF NOT EXISTS organization_id INTEGER NOT NULL DEFAULT 1"
        )
        wrapped.execute(
            "CREATE INDEX IF NOT EXISTS idx_quickbooks_oauth_states_expires_at ON quickbooks_oauth_states (expires_at)"
        )
        subscription_count = wrapped.execute(
            "SELECT COUNT(*) AS count FROM software_subscriptions"
        ).fetchone()["count"]
        if subscription_count == 0:
            wrapped.executemany(
                """
                INSERT INTO software_subscriptions (
                    name, description, category, department, point_of_contact, assigned_users,
                    cost_2024_2025, cost_2025_2026, cost_2026_2027,
                    billing_frequency, renewal_date, renewal_time_frame,
                    vendor_rep, subscribed_since, status, notes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        "ArcGIS Online",
                        "Cloud mapping and spatial analysis platform used for project maps and data visualization.",
                        "GIS / Mapping",
                        "Operations",
                        "Operations",
                        "Planning and analyst team",
                        2800,
                        3100,
                        3300,
                        "Annual",
                        "2026-07-01",
                        "Annual - July",
                        "Esri Customer Success",
                        "2018",
                        "Active",
                        "Confirm named-user allocation before the next renewal.",
                    ),
                    (
                        "Lightcast Analyst",
                        "Labor market and economic data subscription for workforce and industry analysis.",
                        "Labor Market Data",
                        "Research",
                        "Research",
                        "Research team",
                        14500,
                        15250,
                        None,
                        "Annual",
                        "2026-09-01",
                        "Annual - September",
                        "Account Manager TBD",
                        "2020",
                        "Pending Renewal",
                        "2026-2027 pricing pending vendor quote.",
                    ),
                    (
                        "ZoomInfo",
                        "Business contact and company intelligence used for prospecting and market research.",
                        "Sales Intelligence",
                        "Marketing",
                        "Marketing",
                        "Marketing and business development",
                        12000,
                        12600,
                        13200,
                        "Annual",
                        "2027-03-01",
                        "Annual - March",
                        "",
                        "2022",
                        "Needs Review",
                        "Vendor contact needs to be confirmed.",
                    ),
                    (
                        "Canva Teams",
                        "Design collaboration workspace for branded reports, presentations, and marketing assets.",
                        "Design Tools",
                        "Marketing",
                        "Marketing",
                        "Marketing and project managers",
                        1500,
                        1800,
                        2100,
                        "Annual",
                        "2026-12-01",
                        "Annual - December",
                        "Canva Support",
                        "2021",
                        "Active",
                        "Review seat count quarterly.",
                    ),
                ],
            )

        connection.commit()
    finally:
        connection.close()

    _initialized = True


@contextmanager
def get_auth_database_connection():
    """Auth-only transaction: never initializes, seeds, or changes business tables."""
    connection = _connect(connect_timeout=2, options='-c statement_timeout=3000 -c lock_timeout=1000')
    try:
        yield _CompatConnection(connection)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


@contextmanager
def get_database_connection(**connection_options):
    initialize_database()
    connection = _connect(**connection_options)
    wrapped = _CompatConnection(connection)

    try:
        from .refresh_limits import current_budget
        budget = current_budget()
        if budget and budget.owner:
            from .services.report_refresh_store import fence
            fence(connection, *budget.owner)
        yield wrapped
        if budget and connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            budget.remaining()
            if budget.owner:
                fence(connection, *budget.owner)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()
