"""Atomic cross-process claims and fenced publication; no provider dispatch here."""
import hashlib
import json
import os
from uuid import uuid4

from psycopg.types.json import Jsonb
from .. import database
from ..refresh_limits import RefreshLimits


def transaction(action):
    limits = RefreshLimits.from_env()
    with database._connect(connect_timeout=2, options=f'-c statement_timeout={limits.db_timeout_ms} -c lock_timeout=1000') as connection:
        from ..refresh_limits import current_budget
        result = action(connection)
        if current_budget(): current_budget().remaining()
        return result


def identity(kind, parameters, organization_id, module):
    # Include configured provider identity, never credential secrets or bearer tokens.
    def first(*names, default=''):
        return next((os.environ[name].strip() for name in names if os.getenv(name)),default)
    # Unrelated provider settings must not split ownership between a web process
    # and e.g. a newsletter cron that only has Dynamics configuration.
    if kind in {'employee','billable'}:
        sources={'account':first('HARVEST_ACCOUNT_ID'),
                 'base':first('HARVEST_API_BASE',default='https://api.harvestapp.com/v2').rstrip('/'),
                 'history_start':first('HARVEST_HISTORY_START_DATE',default='2022-01-01')}
    elif kind=='seo':
        sources={'site':first('GOOGLE_SEARCH_CONSOLE_SITE_URL',default='sc-domain:camoinassociates.com')}
    elif kind=='economic':
        sources={}
    elif kind=='financials':
        sources={'client':first('QUICKBOOKS_CLIENT_ID','QB_CLIENT_ID','INTUIT_CLIENT_ID'),
                 'start_year':first('QUICKBOOKS_FINANCIALS_START_YEAR','QB_FINANCIALS_START_YEAR',default='2021')}
    else:
        sources={'tenant':first('TENANT_ID','Tenant_ID'),'principal':first('CLIENT_ID','Application_ID'),
                 'scope':first('DYNAMICS_SCOPE'),'base':first('DYNAMICS_API_URL').rstrip('/')}
        if kind in {'website','service_marketing'}:
            sources['ga4_property']=first('GA4_PROPERTY_ID')
    if kind == 'financials':
        def connection_identity(connection):
            row=connection.execute('SELECT realm_id, environment FROM quickbooks_connections WHERE organization_id=%s', (organization_id,)).fetchone()
            return dict(row) if row else None
        sources['quickbooks_connection']=transaction(connection_identity) or {
            'realm_id':first('QUICKBOOKS_REALM_ID','QB_REALM_ID','INTUIT_REALM_ID','QUICKBOOKS_COMPANY_ID'),
            'environment':first('QUICKBOOKS_ENVIRONMENT','QB_ENVIRONMENT','INTUIT_ENVIRONMENT',default='sandbox').lower()}
    scope = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()
    value = {'type': kind, 'parameters': parameters, 'organization': organization_id, 'module': module, 'scope': scope}
    key = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return key, scope


def read(key):
    def action(connection):
        row = connection.execute('SELECT *, clock_timestamp() AS observed_at FROM report_refresh_state WHERE report_key=%s', (key,)).fetchone()
        if row and row['status'] == 'running' and row['lease_expires_at'] <= row['observed_at']:
            row = connection.execute("UPDATE report_refresh_state SET status='interrupted', error_code='owner_expired', completed_at=clock_timestamp() WHERE report_key=%s AND execution_id=%s AND status='running' RETURNING *, clock_timestamp() AS observed_at", (key,row['execution_id'])).fetchone() or row
        return dict(row) if row else None
    return transaction(action)


def claim(kind, parameters, organization_id, module, *, manual=False, scheduled=False, ttl=0):
    limits = RefreshLimits.from_env()
    key, scope = identity(kind, parameters, organization_id, module)
    def action(connection):
        # Serialize the bounded global capacity check and claims across web processes.
        connection.execute('SELECT pg_advisory_xact_lock(66360, 60)')
        # The transaction advisory lock serializes claimers. Read an active lease
        # without waiting on its final publication transaction's row lock.
        row = connection.execute('SELECT *, clock_timestamp() AS observed_at FROM report_refresh_state WHERE report_key=%s', (key,)).fetchone()
        if row:
            # Lease grace protects rollback/kill cleanup even if the deadline has passed.
            if row['lease_expires_at'] > row['observed_at']:
                return dict(row), False
            if not manual:
                if row['last_success_at'] and (row['observed_at']-row['last_success_at']).total_seconds() < ttl and row['status']=='succeeded':
                    return dict(row), False
                if row.get('error_code')!='owner_expired' and row['status'] in {'failed','timed_out','interrupted'} and row['completed_at'] and (row['observed_at']-row['completed_at']).total_seconds() < limits.failure_backoff_seconds:
                    return dict(row), False
        if kind in {'legacy_quality','legacy_metrics'}:
            shared=connection.execute("SELECT report_key FROM report_refresh_state WHERE report_type IN ('legacy_quality','legacy_metrics') AND report_key<>%s AND data_scope=%s AND status='running' AND lease_expires_at>clock_timestamp() LIMIT 1",(key,scope)).fetchone()
            if shared:
                blocked=dict(row) if row else None
                if blocked: blocked.update(status='busy',error_code='shared_mirror_in_use')
                return blocked,False
        active = connection.execute("SELECT COUNT(*) AS count FROM report_refresh_state WHERE lease_expires_at>clock_timestamp() AND status='running'").fetchone()['count']
        if active >= limits.max_concurrent_executions:
            # Do not mislabel an old successful result as a completed new manual
            # refresh when another report has exhausted global capacity.
            blocked = dict(row) if row else None
            if blocked:
                blocked.update(status='busy', error_code='refresh_capacity')
            return blocked, False
        execution_id = uuid4()
        row = connection.execute("""INSERT INTO report_refresh_state
            (report_key,organization_id,module,report_type,parameters,data_scope,execution_id,status,trigger,
             started_at,deadline_at,lease_expires_at,request_limit)
            VALUES (%s,%s,%s,%s,%s,%s,%s,'running',%s,clock_timestamp(),
                    clock_timestamp()+%s*interval '1 second',clock_timestamp()+%s*interval '1 second',%s)
            ON CONFLICT(report_key) DO UPDATE SET execution_id=EXCLUDED.execution_id,status='running',trigger=EXCLUDED.trigger,
                started_at=EXCLUDED.started_at,deadline_at=EXCLUDED.deadline_at,lease_expires_at=EXCLUDED.lease_expires_at,
                completed_at=NULL,error_code=NULL,requests_used=0,request_limit=EXCLUDED.request_limit
            RETURNING *, EXTRACT(EPOCH FROM (deadline_at-clock_timestamp())) AS remaining_seconds,
                      clock_timestamp() AS observed_at""",
            (key,organization_id,module,kind,Jsonb(parameters),scope,execution_id,
             'manual' if manual else 'scheduled' if scheduled else 'automatic',limits.total_timeout_seconds,
             limits.total_timeout_seconds+limits.lease_grace_seconds,limits.max_requests)).fetchone()
        return dict(row), True
    return transaction(action)


def fence(connection, key, execution_id):
    row = connection.execute("SELECT execution_id FROM report_refresh_state WHERE report_key=%s AND execution_id=%s AND status='running' AND deadline_at>clock_timestamp() FOR UPDATE", (key,execution_id)).fetchone()
    if not row:
        from ..refresh_limits import RefreshLimitExceeded
        raise RefreshLimitExceeded('ownership_lost')


def finish(key, execution_id, *, payload=None, status='succeeded', error=None, requests=0, publish=None):
    encoded = json.dumps(payload, default=str) if payload is not None else None
    if encoded and len(encoded.encode()) > RefreshLimits.from_env().max_payload_bytes:
        return finish(key,execution_id,status='failed',error='payload_budget_exhausted',requests=requests)
    def action(connection):
        if status=='succeeded' and publish is not None:
            fence(connection,key,execution_id)
            publish(database._CompatConnection(connection))
        # Successful data may only publish while both identity and execution deadline match.
        predicate = " AND deadline_at>clock_timestamp()" if status=='succeeded' else ''
        result = connection.execute("""UPDATE report_refresh_state SET status=%s,error_code=%s,
            completed_at=clock_timestamp(),lease_expires_at=clock_timestamp(),requests_used=%s,
            payload=CASE WHEN %s='succeeded' THEN %s::jsonb ELSE payload END,
            last_success_at=CASE WHEN %s='succeeded' THEN clock_timestamp() ELSE last_success_at END
            WHERE report_key=%s AND execution_id=%s AND status='running'"""+predicate+' RETURNING report_key',
            (status,error,requests,status,encoded,status,key,execution_id)).fetchone()
        if result is None and publish is not None:
            from ..refresh_limits import RefreshLimitExceeded
            raise RefreshLimitExceeded('ownership_lost')
        return result is not None
    return transaction(action)


def progress(key, execution_id, requests):
    return transaction(lambda c: c.execute("UPDATE report_refresh_state SET requests_used=%s WHERE report_key=%s AND execution_id=%s AND status='running' AND deadline_at>clock_timestamp()", (requests,key,execution_id)))
