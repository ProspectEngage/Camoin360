"""Request-triggered finite report execution; no scheduler or permanent queue."""
import asyncio
import inspect
import multiprocessing
import time
from datetime import datetime, timezone
from functools import wraps

from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from ..background_processing import background_config
from ..refresh_limits import RefreshLimits, RefreshBudget, execution_budget, READ_ONLY_REPORT
from . import report_refresh_store as store
from .report_refresh_registry import SPECS, parameters, freshness_seconds

_TASKS = set()


def authorize(user, kind):
    from ..routes.auth import user_has_module
    module=SPECS[kind][0]
    if not isinstance(user,dict) or not user_has_module(user,module):
        raise HTTPException(403,'Report module access required')
    organization=int(user.get('organization_id',1))
    if organization <= 0:
        raise HTTPException(403,'Organization required')
    return organization,module


def public_state(row):
    if row is None:
        return {'status':'busy','error_code':'refresh_capacity','retryable':True}
    status=row['status']
    if status=='running' and row['deadline_at'] <= row.get('observed_at',datetime.now(timezone.utc)):
        status='timed_out'
    return {'report_key':row['report_key'],'report_type':row['report_type'],'execution_id':str(row['execution_id']), 'status':status,
            'status_url':f"/refresh-status/{row['report_key']}?execution_id={row['execution_id']}",
            'deadline_at':row['deadline_at'].isoformat(),'started_at':row['started_at'].isoformat(),
            'last_success_at':row['last_success_at'].isoformat() if row['last_success_at'] else None,
            'error_code':row.get('error_code'),'requests_used':row.get('requests_used',0),
            'request_limit':row['request_limit'],'trigger':row['trigger'],
            'remaining_seconds':max(0,(row['deadline_at']-row.get('observed_at',datetime.now(timezone.utc))).total_seconds())}


def envelope(payload,row):
    result=dict(payload or {})
    state=public_state(row)
    result['refresh']=state
    result['has_saved_data']=payload is not None
    sync=dict(result.get('sync') or {})
    stale = state['status'] != 'succeeded' or not row or not row['last_success_at'] or (
        row.get('observed_at', datetime.now(timezone.utc))-row['last_success_at']
    ).total_seconds() >= freshness_seconds(row['report_type'])
    sync.update(managed_refresh=True, status='syncing' if state['status']=='running' else 'idle' if state['status']=='succeeded' else 'error',
                is_stale=stale, last_error=state.get('error_code') or '',
                last_completed_at=state.get('last_success_at') or sync.get('last_completed_at'))
    result['sync']=sync
    if payload is None:
        result['warning']='No saved report is available. Refresh status is shown; missing values are unknown.'
    return result


def _stop(process):
    if getattr(process, '_closed', False):
        return
    if process.is_alive():
        process.terminate()
    process.join(timeout=1)
    if process.is_alive():
        process.kill()
        process.join(timeout=1)
    if not process.is_alive():
        process.close()


async def _monitor(row, process, pipe, deadline):
    last_save=0; requests=0
    try:
        while process.is_alive() and time.monotonic() < deadline:
            while pipe.poll():
                try: requests=pipe.recv()
                except EOFError: break
            if requests and time.monotonic()-last_save >= 5:
                try:
                    await asyncio.to_thread(store.progress,row['report_key'],str(row['execution_id']),requests)
                except Exception:
                    pass  # Progress is best effort; publication can briefly own the row lock.
                last_save=time.monotonic()
            await asyncio.sleep(.2)
        exit_code=process.exitcode
        expired=time.monotonic()>=deadline or exit_code==124
        await asyncio.to_thread(_stop,process)
        await asyncio.to_thread(store.finish,row['report_key'],str(row['execution_id']),
            status='timed_out' if expired else 'failed',
            error='execution_deadline' if time.monotonic()>=deadline else 'provider_request_deadline' if exit_code==124 else 'executor_interrupted',requests=requests)
    except asyncio.CancelledError:
        await asyncio.shield(asyncio.to_thread(_stop,process))
        await asyncio.shield(asyncio.to_thread(store.finish,row['report_key'],str(row['execution_id']),status='interrupted',error='web_process_stopped',requests=requests))
        raise
    except Exception:
        await asyncio.to_thread(_stop,process)
        # Finite lease remains the recovery boundary if persistence is unavailable.
    finally:
        pipe.close()


def start(row, collector=None):
    from ..workers.report_refresh import execute
    context=multiprocessing.get_context('spawn')
    receiver,sender=context.Pipe(duplex=False)
    deadline=row.get('_monotonic_deadline',time.monotonic()+float(row['remaining_seconds']))
    process=context.Process(target=execute,args=(row,deadline,sender,collector),daemon=True)
    try:
        process.start()
    except BaseException:
        receiver.close();sender.close()
        store.finish(row['report_key'],str(row['execution_id']),status='failed',error='executor_start_failed')
        raise
    sender.close()
    # Monitoring outlives the short acknowledgment request. Its DB calls retain
    # their own statement bounds, rather than inheriting an expired web budget.
    with execution_budget(None):
        task=asyncio.create_task(_monitor(row,process,receiver,deadline))
    _TASKS.add(task);task.add_done_callback(_TASKS.discard)


async def shutdown():
    tasks=list(_TASKS)
    for task in tasks: task.cancel()
    if tasks: await asyncio.gather(*tasks,return_exceptions=True)


async def submit(kind,params,user,*,manual=False,scheduled=False):
    organization,module=authorize(user,kind)
    async def launch():
        started=time.monotonic()
        pending=asyncio.create_task(asyncio.to_thread(store.claim,kind,params,organization,module,manual=manual,scheduled=scheduled,ttl=freshness_seconds(kind)))
        try:
            row,owned=await asyncio.shield(pending)
        except asyncio.CancelledError:
            row,owned=await asyncio.shield(pending)
            if owned: await asyncio.to_thread(store.finish,row['report_key'],str(row['execution_id']),status='interrupted',error='web_process_stopped')
            raise
        if owned:
            row['_monotonic_deadline']=started+RefreshLimits.from_env().total_timeout_seconds
            start(row)
        return row,owned
    task=asyncio.create_task(launch())
    _TASKS.add(task);task.add_done_callback(_TASKS.discard)
    return await asyncio.shield(task)


async def status(key, execution_id, user):
    row=await asyncio.to_thread(store.read,key)
    if row is None: raise HTTPException(404,'Refresh not found')
    organization,module=authorize(user,row['report_type'])
    expected,scope=store.identity(row['report_type'],row['parameters'],organization,module)
    if expected!=key or row['organization_id']!=organization or row['data_scope']!=scope:
        raise HTTPException(404,'Refresh not found')
    state=public_state(row)
    if execution_id and execution_id!=state['execution_id']:
        state.update(status='superseded',error_code='execution_replaced')
    return {'refresh':state,'has_saved_data':row['payload'] is not None}


def managed_report(kind):
    """Preserve FastAPI validation/dependencies and legacy Python service-call tests.

    HTTP calls always receive an injected Request. Trusted direct Python calls
    retain the existing function interface; deployed HTTP cannot omit Request.
    """
    def decorate(function):
        signature=inspect.signature(function)
        @wraps(function)
        async def wrapped(*args,_refresh_request=None,**kwargs):
            if _refresh_request is None:
                return await function(*args,**kwargs)
            for name,parameter in signature.parameters.items():
                if parameter.annotation is Request and kwargs.get(name) is None:
                    kwargs[name]=_refresh_request
            values=signature.bind_partial(*args,**kwargs).arguments
            user=values.get('_user',values.get('user'))
            organization,module=authorize(user,kind)
            params=parameters(kind,values)
            manual=values.get('refresh',False) is True
            readonly=_refresh_request.headers.get('x-report-saved-only')=='true'
            limits=RefreshLimits.from_env()
            # Read existing caches under a policy veto: navigation cannot dispatch
            # a legacy loader while the canonical coordinator decides ownership.
            async def legacy():
                token=READ_ONLY_REPORT.set(True)
                altered=dict(kwargs)
                if 'refresh' in signature.parameters: altered['refresh']=False
                try:
                    return await function(*args,**altered)
                except HTTPException as exc:
                    if exc.status_code==409: return None
                    raise
                finally: READ_ONLY_REPORT.reset(token)
            async def serve_request():
                try:
                    key,_=await asyncio.to_thread(store.identity,kind,params,organization,module)
                    # Legacy table pages must still validate JSON filters and read
                    # the user's requested page instead of returning a refresh summary.
                    old=await legacy() if kind=='legacy_quality' else None
                    if values.get('metadata_only'):
                        return old
                    row=await asyncio.to_thread(store.read,key)
                    payload=old if kind=='legacy_quality' else row.get('payload') if row else None
                    if payload is None: payload=await legacy()
                    if isinstance(payload,dict) and 'sync' in payload and 'last_completed_at' in payload['sync'] and not payload['sync'].get('last_completed_at') and not payload.get('has_saved_data'):
                        if not row or row.get('payload') is None:
                            payload=None
                    processing=background_config()
                    if payload is not None:
                        payload=dict(payload)
                        if 'automatic_refresh_enabled' in payload:
                            payload['automatic_refresh_enabled']=processing.auto_cache_refresh
                        if kind=='newsletter':
                            from .newsletter import next_snapshot_at
                            payload['automatic_updates_enabled']=processing.newsletter_scheduler
                            payload['next_snapshot_at']=next_snapshot_at(datetime.now(timezone.utc)).isoformat() if processing.newsletter_scheduler else None
                    if payload and processing.auto_cache_refresh:
                        payload=dict(payload)
                        if str(payload.get('warning','')).startswith('Automatic '): payload.pop('warning',None)
                    auto=processing.auto_cache_refresh
                    if kind=='newsletter': auto=auto and processing.newsletter_scheduler
                    fresh=bool(row and row['status']=='succeeded' and row['last_success_at'] and
                        (row['observed_at']-row['last_success_at']).total_seconds()<freshness_seconds(kind))
                    if row is None and isinstance(payload,dict) and payload.get('sync',{}).get('is_stale') is False:
                        fresh=True
                    owned=False
                    if not readonly and (manual or auto and not fresh):
                        row,owned=await submit(kind,params,user,manual=manual)
                    if payload is None and row is None and not manual and not auto:
                        raise HTTPException(409,'No saved report is available. Automatic refresh is disabled; select Refresh to load data.')
                    if row is None and payload is not None and (readonly or not manual):
                        return payload
                    result=envelope(payload,row)
                    return JSONResponse(jsonable_encoder(result),status_code=202 if result['refresh']['status']=='running' else 200,headers={'Cache-Control':'private, no-store'})
                except HTTPException:
                    raise
                except Exception:
                    raise HTTPException(503,'Report refresh state is unavailable. Saved data has not been replaced.') from None
            with execution_budget(RefreshBudget(limits,deadline=time.monotonic()+limits.sync_timeout_seconds)):
                try:
                    return await asyncio.wait_for(serve_request(),timeout=limits.sync_timeout_seconds)
                except asyncio.TimeoutError:
                    raise HTTPException(504,"Report acknowledgment deadline reached. Retry to recover the existing refresh status.") from None
        wrapped.__signature__=signature.replace(parameters=[*signature.parameters.values(),inspect.Parameter('_refresh_request',inspect.Parameter.KEYWORD_ONLY,annotation=Request)])
        return wrapped
    return decorate


def bounded_read(function):
    """Bound intentional short report lookups without changing their selection scope."""
    signature=inspect.signature(function)
    @wraps(function)
    async def wrapped(*args,_refresh_request=None,**kwargs):
        if _refresh_request is None:
            return await function(*args,**kwargs)
        # FastAPI records one Request argument, so forward the injected request
        # to legacy handlers that already accepted Request themselves.
        for name,parameter in signature.parameters.items():
            if parameter.annotation is Request and kwargs.get(name) is None:
                kwargs[name]=_refresh_request
        from ..refresh_limits import bounded_http
        limits=RefreshLimits.from_env()
        with execution_budget(RefreshBudget(limits,deadline=time.monotonic()+limits.sync_timeout_seconds)), bounded_http():
            try:
                return await asyncio.wait_for(function(*args,**kwargs),timeout=limits.sync_timeout_seconds)
            except (asyncio.TimeoutError, TimeoutError):
                raise HTTPException(504,'Report lookup deadline reached. Saved data has not been replaced.') from None
    wrapped.__signature__=signature.replace(parameters=[*signature.parameters.values(),inspect.Parameter('_refresh_request',inspect.Parameter.KEYWORD_ONLY,annotation=Request)])
    return wrapped
