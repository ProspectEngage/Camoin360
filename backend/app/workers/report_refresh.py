"""Isolated, finite report executor. Spawned only after an atomic PostgreSQL claim."""
import asyncio
import os
import threading
import time

from ..refresh_limits import RefreshBudget, RefreshLimits, RefreshLimitExceeded, execution_budget, bounded_http


def execute(row, deadline, progress_pipe=None, collector=None):
    # Same-host monotonic clock includes spawn/import time; independent watchdog
    # survives web-parent loss and can terminate blocking SDK/executor threads.
    remaining = deadline-time.monotonic()
    if remaining <= 0:
        os._exit(124)
    watchdog = threading.Timer(remaining, lambda: os._exit(124))
    watchdog.daemon = True
    watchdog.start()
    from .. import database
    from ..services import report_refresh_store as store
    from ..services.report_refresh_registry import collect, CollectedReport
    collect = collector or collect
    database._initialized = True  # Schema migration is a parent/operator prerequisite.
    last_progress = [0.0]
    def progress(requests):
        if progress_pipe is not None and time.monotonic()-last_progress[0] >= 1:
            try:
                progress_pipe.send(requests)
            except (BrokenPipeError, EOFError, OSError):
                pass
            last_progress[0] = time.monotonic()
    budget = RefreshBudget(RefreshLimits.from_env(), deadline=deadline,
                          owner=(row['report_key'],str(row['execution_id'])),progress=progress)
    status,error,payload,publish = 'succeeded',None,None,None
    try:
        with execution_budget(budget), bounded_http():
            payload = asyncio.run(asyncio.wait_for(collect(row['report_type'],row['parameters'],row['organization_id']), timeout=budget.remaining()))
            if isinstance(payload,CollectedReport):
                publish=payload.publish
                payload=payload.payload
            budget.remaining()
            current_key,_=store.identity(row['report_type'],row['parameters'],row['organization_id'],row['module'])
            if current_key!=row['report_key']:
                raise RefreshLimitExceeded('data_scope_changed')
            if isinstance(payload,dict) and payload.get('sync',{}).get('status') in {'error','syncing'}:
                raise RuntimeError('provider_refresh_incomplete')
            if row.get('payload') and str(payload.get('source','')).startswith('Sample') and not str(row['payload'].get('source','')).startswith('Sample'):
                raise RuntimeError('provider_configuration_unavailable')
    except (asyncio.TimeoutError, RefreshLimitExceeded) as exc:
        status='timed_out' if isinstance(exc,asyncio.TimeoutError) or str(exc)=='execution_deadline' else 'failed'
        error=str(exc) if isinstance(exc,RefreshLimitExceeded) else 'execution_deadline'
    except BaseException:
        status,error='failed','provider_failure'
    # asyncio.run has drained its thread executor before ownership is released.
    # If that drain hangs, watchdog terminates the entire child at the deadline.
    try:
        if status=='succeeded':
            try:
                with execution_budget(budget):
                    store.finish(row['report_key'],str(row['execution_id']),payload=payload,
                                 requests=budget.requests,publish=publish)
            except Exception as exc:
                code=str(exc) if isinstance(exc,RefreshLimitExceeded) else 'publication_failure'
                store.finish(row['report_key'],str(row['execution_id']),status='timed_out' if code=='execution_deadline' else 'failed',error=code,requests=budget.requests)
        else:
            store.finish(row['report_key'],str(row['execution_id']),status=status,error=error,requests=budget.requests)
    finally:
        watchdog.cancel()
        if progress_pipe is not None:
            progress_pipe.close()
