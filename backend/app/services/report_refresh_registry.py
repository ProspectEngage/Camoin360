"""Allowlisted report collectors. No arbitrary callable, URL, SQL or credential input."""
from datetime import date, datetime, timezone
from dataclasses import dataclass
import json
from fastapi import HTTPException


@dataclass
class CollectedReport:
    payload: dict
    publish: object  # Allowlisted local SQL callback; never accepted from HTTP.

# module, freshness TTL (seconds). Provider/scope identity is added by the store.
SPECS = {
    'website': ('management',1800), 'seo': ('management',21600), 'service_marketing': ('management',21600),
    'employee': ('management',1800), 'financials': ('management',900), 'economic': ('management',21600),
    'projects': ('management',600), 'rfp': ('management',600), 'service_financials': ('management',600),
    'sales': ('management',600), 'sales_rfp': ('management',600), 'backlog': ('management',600),
    'billable': ('management',1800), 'surveys': ('management',300), 'newsletter': ('management',3600),
    'qualified': ('prospecting',300), 'conversion': ('prospecting',300), 'sector': ('main',900),
    'legacy_quality': ('main',3600), 'legacy_metrics': ('main',300), 'maintenance_total': ('main',86400),
}


def freshness_seconds(kind):
    """Honor existing freshness overrides in the coordinator as well as readers."""
    import os
    from ..background_processing import maintenance_cadence
    if kind == 'maintenance_total':
        return maintenance_cadence('total_seconds')
    variables = {'website':'MARKETING_METRICS_SYNC_STALE_SECONDS',
                 'seo':'SEARCH_CONSOLE_CACHE_TTL_SECONDS',
                 'service_marketing':'SERVICE_LINE_METRICS_SYNC_STALE_SECONDS',
                 'employee':'EMPLOYEE_PRODUCTIVITY_SYNC_STALE_SECONDS',
                 'legacy_quality':'DATA_QUALITY_SYNC_STALE_SECONDS'}
    name = variables.get(kind)
    if not name:
        return SPECS[kind][1]
    try:
        value = int(os.getenv(name, str(SPECS[kind][1])))
        if value <= 0:
            raise ValueError
        return value
    except ValueError:
        raise ValueError(f'Invalid {name}') from None


def parameters(kind, values):
    if kind in {'legacy_quality','legacy_metrics','financials','economic','projects','rfp','service_financials','sales','sales_rfp','backlog','surveys','newsletter','sector','service_marketing','maintenance_total'}:
        return {}
    if kind in {'website','seo'}:
        return {'range': values.get('range','since_2022')}
    allowed = {'employee': ('year','month','quarter','start_date','end_date'),
               'billable': ('year','month'), 'qualified': ('year','month','limit','quarter','start_date','end_date'),
               'conversion': ('limit','years','match_mode','pe_clients','bucket_overrides','trade_show_terms','exclusion_keywords','size_threshold')}[kind]
    result = {name: value.isoformat() if isinstance(value,date) else value for name in allowed if (value:=values.get(name)) is not None}
    if len(json.dumps(result,default=str).encode()) > 16384:
        raise HTTPException(422,'Report parameters exceed the request budget')
    return result


def reporting_arguments(params):
    params = dict(params)
    filters = {}
    for name in ('quarter','start_date','end_date'):
        if name in params:
            value = params.pop(name)
            filters[name] = date.fromisoformat(value) if name.endswith('_date') else value
    if params.get('month') and not params.get('year'):
        filters['quarter'] = filters.get('quarter') or (params['month']-1)//3+1
    if filters:
        params['reporting_filters'] = filters
    return params


async def collect(kind, params, organization_id):
    from . import dynamics
    if kind == 'website':
        return await dynamics._load_website_visit_metrics_from_dynamics(params['range'],force_refresh=True)
    if kind == 'seo':
        from . import search_console
        import asyncio
        from calendar import monthrange
        started=datetime.now(timezone.utc).isoformat()
        metrics,earliest,latest=await asyncio.to_thread(search_console.fetch_search_console_monthly_metrics)
        previous=search_console.get_search_console_metrics()
        by_month={row['month']:row for row in previous['months']}
        for row in metrics:
            by_month[row['month']]={**row,'period':date.fromisoformat(row['month']+'-01').strftime("%b '%y")}
        start=search_console._range_start(params['range'],datetime.now(timezone.utc).date())
        months=[]
        for key,row in sorted(by_month.items()):
            day=date.fromisoformat(key+'-01')
            if start is None or day.replace(day=monthrange(day.year,day.month)[1])>=start:
                months.append(row)
        completed=datetime.now(timezone.utc).isoformat()
        earliest=earliest.isoformat() if earliest else None
        latest=latest.isoformat() if latest else None
        payload={'site_url':search_console.SEARCH_CONSOLE_SITE_URL,'months':months,'updated_at':completed,
                 'sync':{'status':'idle','last_started_at':started,'last_completed_at':completed,
                         'last_error':'','is_stale':False,'earliest_available_date':earliest,'latest_available_date':latest}}
        def publish(connection):
            search_console._upsert_monthly_metrics(connection,metrics)
            connection.execute("UPDATE search_console_sync SET status='idle',last_started_at=?,last_completed_at=?,last_error='',earliest_available_date=?,latest_available_date=? WHERE id=1",(started,completed,earliest,latest))
        return CollectedReport(payload,publish)
    if kind == 'service_marketing':
        from .service_line_metrics import _load_service_line_marketing_metrics
        return await _load_service_line_marketing_metrics()
    if kind == 'employee':
        from .harvest import _load_employee_weekly_hours_from_harvest
        return await _load_employee_weekly_hours_from_harvest(**reporting_arguments(params))
    if kind == 'billable':
        from .harvest import get_billable_breakdown
        return await get_billable_breakdown(**params,force_refresh=True)
    if kind == 'financials':
        from .quickbooks import get_company_financials
        return await get_company_financials(user={'organization_id':organization_id},force_refresh=True)
    if kind == 'economic':
        from .economic_indicators import get_economic_indicators
        return await get_economic_indicators(force_refresh=True)
    if kind == 'qualified':
        return await dynamics.get_pe_qualified_leads(**reporting_arguments(params),force_refresh=True)
    if kind == 'conversion':
        return await dynamics.get_marketing_list_conversion_analysis(**params)
    if kind == 'surveys':
        from .surveys import get_completed_surveys
        return await get_completed_surveys(force_refresh=True)
    if kind == 'newsletter':
        from .newsletter import capture_if_due, get_newsletter_metrics
        from ..refresh_limits import READ_ONLY_REPORT
        # Capture errors must fail the owned execution; the old report remains
        # available. The read helper's warning fallback must not turn failure
        # into a successful refresh or dispatch a second provider request.
        await capture_if_due()
        token = READ_ONLY_REPORT.set(True)
        try:
            result = await get_newsletter_metrics()
        finally:
            READ_ONLY_REPORT.reset(token)
        result['warning'] = ''
        return result
    if kind in {'legacy_quality','legacy_metrics'}:
        accounts=await dynamics._fetch_accounts_data_quality_from_dynamics(1000 if kind=='legacy_metrics' else None,force_refresh=True)
        completed=datetime.now(timezone.utc).isoformat()
        rows=[dynamics._prepare_data_quality_cache_row(account,completed) for account in accounts if account.get('accountid')]
        payload={'status':'idle','last_completed_at':completed,'row_count':len(rows)}
        def publish(connection):
            connection.execute('DELETE FROM account_data_quality_cache')
            # Keys/columns come exclusively from the existing allowlisted row preparer.
            if rows:
                columns=tuple(rows[0])
                connection.executemany(f"INSERT INTO account_data_quality_cache ({','.join(columns)}) VALUES ({','.join(':'+column for column in columns)})",rows)
            connection.execute("UPDATE account_data_quality_sync SET status='idle',last_started_at=?,last_completed_at=?,last_error='',row_count=? WHERE id=1",(completed,completed,len(rows)))
        return CollectedReport(payload,publish)
    if kind == 'maintenance_total':
        from .maintenance_observations import refresh_total_account_count
        result = await refresh_total_account_count()
        if result.get('status') != 'idle':
            raise RuntimeError('maintenance_total_busy_or_failed')
        return result
    functions = {'projects':'get_project_creation_metrics','rfp':'get_rfp_success_rate_metrics',
        'service_financials':'get_service_line_financial_metrics','sales':'get_sales_outlook_metrics',
        'sales_rfp':'get_sales_outlook_rfp_metrics','backlog':'get_contract_backlog_metrics','sector':'get_account_sector_counts'}
    return await getattr(dynamics,functions[kind])(force_refresh=True)
