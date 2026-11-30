"""Refresh resource limits shared by isolated report executors and maintenance."""
import asyncio
import contextvars
import math
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, fields

READ_ONLY_REPORT = contextvars.ContextVar('read_only_report', default=False)
ACTIVE_BUDGET = contextvars.ContextVar('refresh_budget', default=None)


class RefreshLimitExceeded(RuntimeError):
    pass


@dataclass(frozen=True)
class RefreshLimits:
    http_timeout_seconds: int = 15
    total_timeout_seconds: int = 300
    sync_timeout_seconds: int = 10
    max_requests: int = 512
    max_retries: int = 2
    max_retry_delay_seconds: int = 10
    db_timeout_ms: int = 3000
    lease_grace_seconds: int = 10
    max_concurrent_executions: int = 2
    failure_backoff_seconds: int = 300
    max_payload_bytes: int = 16777216

    @classmethod
    def from_env(cls):
        bounds = {'http_timeout_seconds': (1, 30), 'total_timeout_seconds': (15, 600),
                  'sync_timeout_seconds': (2, 10), 'max_requests': (1, 4096),
                  'max_retries': (0, 3), 'max_retry_delay_seconds': (0, 30),
                  'db_timeout_ms': (100, 5000), 'lease_grace_seconds': (10, 30),
                  'max_concurrent_executions': (1, 8), 'failure_backoff_seconds': (30, 3600),
                  'max_payload_bytes': (1024, 33554432)}
        values = {}
        for field in fields(cls):
            name = 'REFRESH_' + field.name.upper()
            try:
                value = int(os.getenv(name, str(field.default)))
                if not bounds[field.name][0] <= value <= bounds[field.name][1]:
                    raise ValueError
            except (ValueError, TypeError):
                raise ValueError(f'Invalid {name}') from None
            values[field.name] = value
        return cls(**values)


class RefreshBudget:
    def __init__(self, limits=None, *, deadline=None, owner=None, progress=None):
        self.limits = limits or RefreshLimits.from_env()
        self.deadline = deadline if deadline is not None else time.monotonic() + self.limits.total_timeout_seconds
        self.owner = owner
        self.requests = 0
        self.progress = progress
        self.cancelled = False

    def remaining(self):
        if self.cancelled:
            raise RefreshLimitExceeded("execution_cancelled")
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise RefreshLimitExceeded('execution_deadline')
        return remaining

    def request_timeout(self):
        return min(self.limits.http_timeout_seconds, self.remaining())

    def consume(self):
        self.remaining()
        if self.requests >= self.limits.max_requests:
            raise RefreshLimitExceeded('request_budget_exhausted')
        self.requests += 1
        if self.progress:
            self.progress(self.requests)

    def retry_delay(self, delay):
        if not math.isfinite(delay) or delay < 0 or delay > self.limits.max_retry_delay_seconds or delay >= self.remaining():
            raise RefreshLimitExceeded('retry_delay_exceeds_budget')
        return delay


@contextmanager
def execution_budget(budget):
    token = ACTIVE_BUDGET.set(budget)
    try:
        yield budget
    finally:
        ACTIVE_BUDGET.reset(token)


def current_budget():
    return ACTIVE_BUDGET.get()


def sdk_request_options():
    budget = current_budget()
    if budget is None:
        return {}
    budget.consume()
    return {'timeout': budget.request_timeout(), 'retry': None}


# Stable class references survive tests replacing a provider module's client factory.
import httpx as _httpx
import requests as _requests
_HTTPX_CLIENT = _httpx.AsyncClient
_REQUESTS_SESSION = _requests.Session
_HTTP_INSTALLED = False


@contextmanager
def bounded_http():
    """Install context-aware hooks once. Unbudgeted traffic is unchanged.

    Pinned HTTPX 0.28.1 hook counts redirect hops; send bounds whole response time.
    Blocking auth HTTP receives a child-local watchdog as well as socket timeout.
    """
    global _HTTP_INSTALLED
    if not _HTTP_INSTALLED:
        import threading
        single = _HTTPX_CLIENT._send_single_request
        send = _HTTPX_CLIENT.send
        request = _REQUESTS_SESSION.request
        async def single_bounded(client, req):
            budget = current_budget()
            if budget:
                budget.consume()
                timeout = budget.request_timeout()
                req.extensions['timeout'] = dict(connect=timeout,read=timeout,write=timeout,pool=timeout)
            return await single(client,req)
        async def send_bounded(client, req, *args, **kwargs):
            budget = current_budget()
            if budget:
                return await asyncio.wait_for(send(client,req,*args,**kwargs),timeout=budget.request_timeout())
            return await send(client,req,*args,**kwargs)
        def request_bounded(session, *args, **kwargs):
            budget = current_budget()
            if not budget:
                return request(session,*args,**kwargs)
            budget.consume()
            timeout = budget.request_timeout()
            kwargs['timeout'] = timeout
            timer = None
            if budget.owner:
                # Only isolated report children carry owner IDs. Never exit web/worker.
                timer = threading.Timer(timeout,lambda: os._exit(124))
                timer.daemon = True; timer.start()
            try:
                return request(session,*args,**kwargs)
            finally:
                if timer: timer.cancel()
        _HTTPX_CLIENT._send_single_request = single_bounded
        _HTTPX_CLIENT.send = send_bounded
        _REQUESTS_SESSION.request = request_bounded
        _HTTP_INSTALLED = True
    yield
