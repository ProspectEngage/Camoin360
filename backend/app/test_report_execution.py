"""Real PostgreSQL/process tests with synthetic collectors; never live providers."""
import asyncio
import json
import multiprocessing as mp
import os
import signal
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from . import database
from .refresh_limits import RefreshLimits, RefreshBudget, RefreshLimitExceeded, execution_budget, bounded_http
from .services import report_refresh_store as store
from .testing_support import temporary_database


def synthetic_user(token):
    from fastapi import HTTPException
    if token not in {'org:1','org:2'}: raise HTTPException(401,'Synthetic token required')
    return {'organization_id':int(token[-1]),'role':'user','modules':['management','main','prospecting']}


async def synthetic_collect(kind, params, organization):
    from .refresh_limits import current_budget
    budget=current_budget()
    with database.get_database_connection() as connection:
        behavior=connection.execute('SELECT mode, delay FROM synthetic_refresh_behavior WHERE organization_id=?', (organization,)).fetchone()
        if kind != 'maintenance_total':
            connection.execute('INSERT INTO synthetic_provider_calls (organization_id,execution_id,pid) VALUES (?,?,?)', (organization,budget.owner[1],os.getpid()))
    budget.consume()
    mode=behavior['mode'] if behavior else 'normal'
    delay=float(behavior['delay']) if behavior else .2
    if mode=='blocked':
        time.sleep(60)  # Hard watchdog must terminate blocking SDK work.
    await asyncio.sleep(delay)
    if mode=='failure': raise RuntimeError('synthetic provider failure')
    if mode=='budget':
        for _ in range(20): budget.consume()
    if kind=='maintenance_total':
        from .services import maintenance_observations as observations, maintenance_dynamics as query
        async def count():
            with database.get_database_connection() as connection:
                connection.execute('INSERT INTO synthetic_provider_calls VALUES (?,?,?)',(organization,budget.owner[1],os.getpid()))
            return 42
        client=AsyncMock();client.__aenter__.return_value=client;client.total_count.side_effect=count
        with patch.object(observations,'MaintenanceDynamicsClient',return_value=client):
            result=await observations.refresh_total_account_count(force=True)
        if result.get('status') != 'idle': raise RuntimeError('maintenance_busy')
        return result
    return {'rows':[{'organization_id':organization,'execution_id':budget.owner[1]}], 'updated_at':'2026-11-30T00:00:00+00:00','source':'Synthetic'}


def synthetic_web(url, port, profile):
    from urllib.parse import urlparse, parse_qs
    schema=parse_qs(urlparse(url).query)['options'][0].split('=')[-1]
    os.environ.update(DATABASE_URL=url,TEST_DATABASE_URL=url,BACKGROUND_PROCESSING_PROFILE=profile,
        AUTH_DATABASE_SCHEMA=schema,
        BACKGROUND_PROCESSING_ENABLED='false' if profile=='testing' else 'true',
        AUTO_CACHE_REFRESH_ENABLED='false' if profile=='testing' else 'true',
        NEWSLETTER_SCHEDULER_ENABLED='false',REFRESH_TOTAL_TIMEOUT_SECONDS='15',REFRESH_HTTP_TIMEOUT_SECONDS='1',
        REFRESH_MAX_REQUESTS='4',AUTH_SECRET_KEY='synthetic-report-deployment-key-not-production')
    import uvicorn
    from . import main
    from .routes import auth
    from .services import report_refresh
    database.DATABASE_URL=url
    database._initialized=True
    main.get_user_from_token=synthetic_user
    auth.get_user_from_token=synthetic_user
    original=report_refresh.start
    report_refresh.start=lambda row: original(row,collector=synthetic_collect)
    uvicorn.run(main.app,host='127.0.0.1',port=port,log_level='error')


def claim_in_process(url, kind, organization, manual, ready, output):
    database.DATABASE_URL=url;database._initialized=True
    ready.wait(5)
    try:
        from .services.report_refresh_registry import SPECS
        row,owned=store.claim(kind,{},organization,SPECS[kind][0],manual=manual)
        output.put((str(row['execution_id']) if row else None,owned))
    except Exception as error:
        output.put((type(error).__name__,False))


def publish_in_process(url, row, output):
    database.DATABASE_URL=url;database._initialized=True
    output.put(store.finish(row['report_key'],row['execution_id'],payload={'rows':['stale']}))


def paused_publication(url, row, ready, release, output):
    database.DATABASE_URL=url;database._initialized=True
    def publish(connection):
        ready.set()
        if not release.wait(5): raise RuntimeError('Synthetic publication timeout')
    output.put(store.finish(row['report_key'],row['execution_id'],payload={'rows':['published']},publish=publish))


def execute_in_process(url, row):
    database.DATABASE_URL=url;database._initialized=True
    from .workers.report_refresh import execute
    execute(row,time.monotonic()+15,None,synthetic_collect)


def synthetic_maintenance_worker(url, ready, release, output):
    database.DATABASE_URL=url;database._initialized=True
    os.environ.update(BACKGROUND_PROCESSING_PROFILE='optimized',BACKGROUND_PROCESSING_ENABLED='true',
                      MAINTENANCE_REFRESH_INTERVAL_SECONDS='300')
    from .workers import maintenance_refresh as worker
    from .services import maintenance_observations as observations
    async def count():
        with database.get_database_connection() as connection:
            connection.execute('INSERT INTO synthetic_provider_calls VALUES (1,?,?)',('maintenance-worker',os.getpid()))
        ready.set()
        while not release.is_set(): await asyncio.sleep(.05)
        return 42
    async def run():
        client=AsyncMock();client.__aenter__.return_value=client;client.total_count.side_effect=count
        plan={'discovery':False,'total':True,'counts':False,'data_health':False,'count_days_due':0}
        config=worker.WorkerConfig.from_env()
        assert config.interval_seconds==300
        with patch.object(worker,'read_due_plan',return_value=plan),patch.object(observations,'MaintenanceDynamicsClient',return_value=client):
            result=await worker.run_cycle(worker_config=config)
        output.put(result['tasks'])
    asyncio.run(run())


class LimitsTest(unittest.IsolatedAsyncioTestCase):
    async def test_search_console_stages_and_atomically_publishes_saved_data(self):
        from .services import search_console as seo, report_refresh_registry as registry
        from datetime import date
        isolated=temporary_database();isolated.start();self.addCleanup(isolated.stop)
        old={'month':'2026-01','clicks':5,'impressions':10,'ctr':.5,'average_position':2,'data_through_date':'2026-01-31'}
        with database.get_database_connection() as c: seo._upsert_monthly_metrics(c,[old])
        params={'range':'since_2022'}
        previous,_=store.claim('seo',params,1,'management',manual=True)
        store.finish(previous['report_key'],previous['execution_id'],payload={'months':[old]})
        row,_=store.claim('seo',params,1,'management',manual=True)
        with patch.object(seo,'fetch_search_console_monthly_metrics',return_value=([{**old,'clicks':9}],date(2026,1,1),date(2026,1,31))):
            result=await registry.collect('seo',params,1)
        self.assertEqual(result.payload['months'][0]['clicks'],9)
        self.assertEqual(seo.get_search_console_metrics()['months'][0]['clicks'],5)
        def failed_publication(connection):
            result.publish(connection)
            raise RuntimeError('Synthetic publication failure')
        with self.assertRaises(RuntimeError):
            store.finish(row['report_key'],row['execution_id'],payload=result.payload,publish=failed_publication)
        self.assertEqual(seo.get_search_console_metrics()['months'][0]['clicks'],5)
        self.assertEqual(store.read(row['report_key'])['payload']['months'][0]['clicks'],5)
        self.assertTrue(store.finish(row['report_key'],row['execution_id'],payload=result.payload,publish=result.publish))
        self.assertEqual(seo.get_search_console_metrics()['months'][0]['clicks'],9)

    async def test_legacy_quality_publication_preserves_old_mirror_on_payload_failure(self):
        from .services import dynamics, report_refresh_registry as registry
        isolated=temporary_database();isolated.start();self.addCleanup(isolated.stop)
        with database.get_database_connection() as c:
            c.execute("INSERT INTO account_data_quality_cache (accountid,name,synced_at) VALUES ('old','Saved','2026-01-01')")
        row,_=store.claim('legacy_quality',{},1,'main',manual=True)
        with patch.object(dynamics,'_fetch_accounts_data_quality_from_dynamics',AsyncMock(return_value=[{'accountid':'new','name':'New'}])):
            result=await registry.collect('legacy_quality',{},1)
        with patch.dict(os.environ,{'REFRESH_MAX_PAYLOAD_BYTES':'1024'}):
            store.finish(row['report_key'],row['execution_id'],payload={'oversize':'x'*2048},publish=result.publish)
        with database.get_database_connection() as c:
            self.assertEqual(c.execute('SELECT accountid FROM account_data_quality_cache').fetchone()['accountid'],'old')
        next_row,owned=store.claim('legacy_quality',{},1,'main',manual=True)
        self.assertTrue(owned)
        store.finish(next_row['report_key'],next_row['execution_id'],payload=result.payload,publish=result.publish)
        with database.get_database_connection() as c:
            self.assertEqual(c.execute('SELECT accountid FROM account_data_quality_cache').fetchone()['accountid'],'new')

    async def test_quickbooks_token_rotation_cannot_overwrite_newer_connection(self):
        from .services import quickbooks
        isolated=temporary_database();isolated.start();self.addCleanup(isolated.stop)
        with database.get_database_connection() as c:
            c.execute("INSERT INTO quickbooks_connections (organization_key,organization_id,realm_id,access_token,refresh_token) VALUES ('one',1,'realm','old-access','old-refresh'),('two',2,'other','other-access','other-refresh')")
        config={'token_source':'database','organization_id':1,'realm_id':'realm',
                'client_id':'synthetic','client_secret':'synthetic','refresh_token':'old-refresh'}
        client=AsyncMock()
        client.post.return_value=httpx.Response(200, request=httpx.Request('POST','https://synthetic.invalid/oauth'), json={'access_token':'new-access','refresh_token':'new-refresh'})
        self.assertEqual(await quickbooks._get_access_token(client,config),'new-access')
        with self.assertRaisesRegex(RefreshLimitExceeded,'data_scope_changed'):
            await quickbooks._get_access_token(client,config)
        with database.get_database_connection() as c:
            rows=c.execute('SELECT refresh_token FROM quickbooks_connections ORDER BY organization_id').fetchall()
        self.assertEqual([r['refresh_token'] for r in rows],['new-refresh','other-refresh'])

    async def test_newsletter_provider_failure_is_not_published_as_success(self):
        from .services import newsletter, report_refresh_registry as registry
        with patch.object(newsletter, 'capture_if_due', AsyncMock(side_effect=RuntimeError('synthetic failure'))), patch.object(newsletter, 'get_newsletter_metrics', AsyncMock()) as read:
            with self.assertRaises(RuntimeError): await registry.collect('newsletter',{},1)
            read.assert_not_awaited()

    def test_saved_report_freshness_is_not_reset_by_testing_navigation(self):
        from datetime import timedelta
        from .services.report_refresh import envelope
        from .testing_support import running_refresh_row
        row=running_refresh_row('financials')
        row.update(status='succeeded',last_success_at=row['observed_at']-timedelta(days=1))
        self.assertTrue(envelope({'rows':[42]},row)['sync']['is_stale'])

    def test_validation_and_remaining_budget(self):
        for name in ('REFRESH_TOTAL_TIMEOUT_SECONDS','REFRESH_HTTP_TIMEOUT_SECONDS','REFRESH_DB_TIMEOUT_MS','REFRESH_MAX_REQUESTS'):
            with patch.dict(os.environ,{name:'-1'}), self.assertRaises(ValueError): RefreshLimits.from_env()
        budget=RefreshBudget(replace(RefreshLimits(),max_requests=1),deadline=time.monotonic()+1)
        budget.consume()
        with self.assertRaisesRegex(RefreshLimitExceeded,'request_budget_exhausted'): budget.consume()
        with self.assertRaisesRegex(RefreshLimitExceeded,'retry_delay'): budget.retry_delay(5)
        budget.cancelled=True
        with self.assertRaises(RefreshLimitExceeded): budget.remaining()

    async def test_http_timeout_and_pagination_request_budget(self):
        calls=0
        async def transport(request):
            nonlocal calls
            calls+=1
            return httpx.Response(200,json={'value':calls})
        budget=RefreshBudget(replace(RefreshLimits(),max_requests=2))
        with execution_budget(budget),bounded_http():
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
                await client.get('https://synthetic.invalid/page1')
                await client.get('https://synthetic.invalid/page2')
                with self.assertRaises(RefreshLimitExceeded): await client.get('https://synthetic.invalid/page3')
        self.assertEqual(calls,2)
        async def slow(request):
            await asyncio.sleep(2)
            return httpx.Response(200)
        with execution_budget(RefreshBudget(replace(RefreshLimits(),http_timeout_seconds=.02))),bounded_http():
            async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as client:
                with self.assertRaises(asyncio.TimeoutError): await client.get('https://synthetic.invalid/slow')

    async def test_quickbooks_retry_delay_and_retry_exhaustion(self):
        from .services import quickbooks
        req=httpx.Request('GET','https://synthetic.invalid')
        config={'base_url':'https://synthetic.invalid','realm_id':'synthetic','minor_version':'75'}
        for delay in ('86400','nan','inf','-1','bad value'):
            client=AsyncMock();client.get.return_value=httpx.Response(429,headers={'Retry-After':delay},request=req)
            with patch.object(quickbooks.asyncio,'sleep',AsyncMock()) as sleep:
                with self.assertRaises(RefreshLimitExceeded): await quickbooks._fetch_report(client,config,'synthetic','ProfitAndLoss',{})
                sleep.assert_not_awaited()
        client=AsyncMock();client.get.return_value=httpx.Response(429,headers={'Retry-After':'0'},request=req)
        with execution_budget(RefreshBudget(replace(RefreshLimits(),max_retries=1))),patch.object(quickbooks.asyncio,'sleep',AsyncMock()):
            with self.assertRaises(httpx.HTTPStatusError): await quickbooks._fetch_report(client,config,'synthetic','ProfitAndLoss',{})
        self.assertEqual(client.get.await_count,2)


class OwnershipPostgresTest(unittest.TestCase):
    def setUp(self):
        isolated=temporary_database();isolated.start();self.addCleanup(isolated.stop)
        self.url=database.DATABASE_URL
        env=patch.dict(os.environ,{'DATABASE_URL':self.url,'TEST_DATABASE_URL':self.url,'REFRESH_MAX_CONCURRENT_EXECUTIONS':'2'})
        env.start();self.addCleanup(env.stop)

    def test_provider_principal_and_realm_aliases_are_part_of_data_scope(self):
        first=store.identity('website',{},1,'management')
        with patch.dict(os.environ,{'CLIENT_ID':'other-synthetic-principal'}):
            self.assertNotEqual(first,store.identity('website',{},1,'management'))
        with patch.dict(os.environ,{key:'' for key in ('QUICKBOOKS_REALM_ID','QB_REALM_ID','INTUIT_REALM_ID','QUICKBOOKS_COMPANY_ID')}):
            original=store.identity('financials',{},1,'management')
            with patch.dict(os.environ,{'QB_REALM_ID':'other-synthetic-realm'}):
                self.assertNotEqual(original,store.identity('financials',{},1,'management'))
        newsletter=store.identity('newsletter',{},1,'management')
        with patch.dict(os.environ,{'QB_CLIENT_ID':'irrelevant-to-newsletter','HARVEST_ACCOUNT_ID':'irrelevant-to-newsletter'}):
            self.assertEqual(newsletter,store.identity('newsletter',{},1,'management'))
        seo=store.identity('seo',{},1,'management')
        with patch.dict(os.environ,{'GOOGLE_SEARCH_CONSOLE_SITE_URL':'sc-domain:synthetic.invalid'}):
            self.assertNotEqual(seo,store.identity('seo',{},1,'management'))

    def test_two_backend_processes_and_forced_automatic_claim_same_execution(self):
        ctx=mp.get_context('spawn');ready=ctx.Event();out=ctx.Queue()
        processes=[ctx.Process(target=claim_in_process,args=(self.url,'website',1,manual,ready,out)) for manual in (True,False)]
        for process in processes: process.start()
        ready.set()
        results=[out.get(timeout=10) for _ in processes]
        for process in processes:
            process.join(10);self.assertEqual(process.exitcode,0)
        self.assertEqual(len({r[0] for r in results}),1)
        self.assertEqual(sum(r[1] for r in results),1)
        row,owned=store.claim('website',{},1,'management',manual=True)
        self.assertFalse(owned)
        self.assertEqual(str(row['execution_id']),results[0][0])

    def test_legacy_full_and_limited_mirrors_cannot_overlap_across_processes(self):
        ctx=mp.get_context('spawn');ready=ctx.Event();out=ctx.Queue()
        processes=[ctx.Process(target=claim_in_process,args=(self.url,kind,1,manual,ready,out))
                   for kind,manual in [('legacy_metrics',False),('legacy_quality',True)]]
        for process in processes:process.start()
        ready.set();results=[out.get(timeout=10) for _ in processes]
        for process in processes:process.join(5);self.assertEqual(process.exitcode,0)
        self.assertEqual(sum(owned for _,owned in results),1)
        self.assertEqual(sum(key is None for key,_ in results),1)

    def test_duplicate_claim_returns_during_other_process_publication(self):
        row,_=store.claim('website',{},1,'management',manual=True)
        ctx=mp.get_context('spawn');ready=ctx.Event();release=ctx.Event();out=ctx.Queue()
        process=ctx.Process(target=paused_publication,args=(self.url,row,ready,release,out));process.start()
        try:
            self.assertTrue(ready.wait(10))
            started=time.monotonic()
            duplicate,owned=store.claim('website',{},1,'management',manual=True)
            self.assertFalse(owned);self.assertEqual(duplicate['execution_id'],row['execution_id'])
            self.assertLess(time.monotonic()-started,1)
            release.set();self.assertTrue(out.get(timeout=5));process.join(5)
            self.assertEqual(process.exitcode,0)
        finally:
            release.set()
            if process.is_alive(): process.terminate();process.join(5)

    def test_expired_ownership_recovery_and_stale_publication_fenced(self):
        first,_=store.claim('website',{},1,'management',manual=True)
        store.transaction(lambda c:c.execute("UPDATE report_refresh_state SET deadline_at=clock_timestamp()-interval '2 seconds',lease_expires_at=clock_timestamp()-interval '1 second' WHERE report_key=%s",(first['report_key'],)))
        second,owned=store.claim('website',{},1,'management',manual=True)
        self.assertTrue(owned);self.assertNotEqual(first['execution_id'],second['execution_id'])
        self.assertTrue(store.finish(second['report_key'],second['execution_id'],payload={'rows':['new']}))
        ctx=mp.get_context('spawn');out=ctx.Queue()
        stale=ctx.Process(target=publish_in_process,args=(self.url,first,out));stale.start()
        self.assertFalse(out.get(timeout=10));stale.join(5);self.assertEqual(stale.exitcode,0)
        with execution_budget(RefreshBudget(owner=(first['report_key'],str(first['execution_id'])))):
            with self.assertRaisesRegex(RefreshLimitExceeded,'ownership_lost'):
                with database.get_database_connection() as connection:
                    connection.execute('DELETE FROM maintenance_account_creation_counts')
        self.assertEqual(store.read(second['report_key'])['payload'],{'rows':['new']})

    def test_capacity_and_organization_isolation(self):
        previous,_=store.claim('financials',{},1,'management',manual=True)
        store.finish(previous['report_key'],previous['execution_id'],payload={'rows':[42]})
        one,owned=store.claim('website',{},1,'management',manual=True);self.assertTrue(owned)
        two,owned=store.claim('website',{},2,'management',manual=True);self.assertTrue(owned)
        self.assertNotEqual(one['report_key'],two['report_key'])
        three,owned=store.claim('seo',{},1,'management',manual=True)
        self.assertFalse(owned);self.assertIsNone(three)
        busy,owned=store.claim('financials',{},1,'management',manual=True)
        self.assertFalse(owned);self.assertEqual(busy['status'],'busy')
        self.assertEqual(busy['payload'],{'rows':[42]})
        self.assertEqual(store.read(previous['report_key'])['status'],'succeeded')

    def test_advisory_lock_maintenance_and_report_share_total_ownership(self):
        from .services import maintenance_observations as observations
        async def run():
            async with observations._refresh_lock('total') as acquired:
                self.assertTrue(acquired)
                client=AsyncMock()
                with patch.object(observations,'MaintenanceDynamicsClient',return_value=client):
                    result=await observations.refresh_total_account_count(force=True)
                self.assertEqual(result['status'],'busy');client.assert_not_called()
        asyncio.run(run())


class SyntheticDeploymentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.isolated=temporary_database();cls.isolated.start();cls.url=database.DATABASE_URL
        with database.get_database_connection() as connection:
            connection.execute('CREATE TABLE synthetic_refresh_behavior (organization_id INTEGER PRIMARY KEY, mode TEXT, delay DOUBLE PRECISION)')
            connection.execute('CREATE TABLE synthetic_provider_calls (organization_id INTEGER, execution_id TEXT, pid INTEGER)')
        cls.ctx=mp.get_context('spawn')
        cls.servers=[]
        cls.addClassCleanup(cls.cleanup_servers)
        import socket
        reservations=[]
        for candidate in range(55440,55450):
            listener=socket.socket()
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            try: listener.bind(('127.0.0.1',candidate))
            except OSError:
                listener.close();continue
            reservations.append((candidate,listener))
            if len(reservations)==2: break
        if len(reservations)!=2: raise RuntimeError('Two isolated test ports are required')
        cls.optimized_port,cls.testing_port=[item[0] for item in reservations]
        for (port,listener),profile in zip(reservations,('optimized','testing')):
            listener.close()
            process=cls.ctx.Process(target=synthetic_web,args=(cls.url,port,profile));process.start();cls.servers.append(process)
        deadline=time.monotonic()+15
        for port in (cls.optimized_port,cls.testing_port):
            while True:
                try:
                    if httpx.get(f'http://127.0.0.1:{port}/',timeout=.5).status_code==200:break
                except (httpx.HTTPError,OSError): pass
                if time.monotonic()>deadline:raise RuntimeError('Synthetic web startup failed')
                time.sleep(.1)

    @classmethod
    def cleanup_servers(cls):
        for process in cls.servers:
            if process.is_alive():process.terminate()
            process.join(5)
            if process.is_alive():process.kill();process.join()
        cls.isolated.stop()

    def setUp(self):
        with database.get_database_connection() as connection:
            connection.execute('DELETE FROM report_refresh_state')
            connection.execute('DELETE FROM synthetic_provider_calls')
            connection.execute('DELETE FROM synthetic_refresh_behavior')
            connection.execute("INSERT INTO synthetic_refresh_behavior VALUES (1,'normal',.3),(2,'normal',.3)")
        self.headers={'Authorization':'Bearer org:1'}

    def get(self,port,path,organization=1):
        return httpx.get(f'http://127.0.0.1:{port}{path}',headers={'Authorization':f'Bearer org:{organization}'},timeout=5)

    def wait(self,body,port=None,timeout=20,organization=1):
        port=port or self.testing_port
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            response=self.get(port,body['refresh']['status_url'],organization=organization)
            self.assertEqual(response.status_code,200,response.text)
            result=response.json()
            if result['refresh']['status']!='running':return result
            time.sleep(.1)
        self.fail('Synthetic refresh did not reach a terminal state')

    def test_testing_no_unattended_and_explicit_manual_ack_and_completion(self):
        self.assertEqual(self.get(self.testing_port,'/company-financials').status_code,409)
        with database.get_database_connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) AS n FROM synthetic_provider_calls').fetchone()['n'],0)
        started=time.monotonic();response=self.get(self.testing_port,'/company-financials?refresh=true')
        self.assertEqual(response.status_code,202);self.assertLess(time.monotonic()-started,2)
        self.assertEqual(self.wait(response.json())['refresh']['status'],'succeeded')
        saved=self.get(self.testing_port,'/company-financials').json()
        self.assertEqual(saved['rows'][0]['organization_id'],1)

    def test_two_web_processes_manual_and_automatic_share_provider_sequence(self):
        first=self.get(self.optimized_port,'/company-financials')
        duplicate=self.get(self.testing_port,'/company-financials?refresh=true')
        self.assertEqual(first.status_code,202);self.assertEqual(duplicate.status_code,202)
        self.assertEqual(first.json()['refresh']['execution_id'],duplicate.json()['refresh']['execution_id'])
        self.wait(first.json())
        with database.get_database_connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) AS n FROM synthetic_provider_calls').fetchone()['n'],1)

    def test_cross_organization_status_and_data_are_isolated(self):
        first=self.get(self.testing_port,'/company-financials?refresh=true').json()
        self.assertEqual(self.get(self.testing_port,first['refresh']['status_url'],organization=2).status_code,404)
        second=self.get(self.testing_port,'/company-financials?refresh=true',organization=2).json()
        self.assertNotEqual(first['refresh']['report_key'],second['refresh']['report_key'])
        self.wait(first);self.wait(second,organization=2)
        self.assertEqual(self.get(self.testing_port,'/company-financials',organization=2).json()['rows'][0]['organization_id'],2)

    def test_provider_failure_and_request_budget_preserve_successful_payload(self):
        first=self.get(self.testing_port,'/company-financials?refresh=true').json();self.wait(first)
        original=self.get(self.testing_port,'/company-financials').json()['rows']
        for mode in ('failure','budget'):
            with database.get_database_connection() as connection:
                connection.execute('UPDATE synthetic_refresh_behavior SET mode=? WHERE organization_id=1',(mode,))
            response=self.get(self.testing_port,'/company-financials?refresh=true').json()
            self.assertEqual(self.wait(response)['refresh']['status'],'failed')
            self.assertEqual(self.get(self.testing_port,'/company-financials').json()['rows'],original)

    def test_hard_deadline_stops_blocking_provider_and_retains_data(self):
        first=self.get(self.testing_port,'/company-financials?refresh=true').json();self.wait(first)
        original=self.get(self.testing_port,'/company-financials').json()['rows']
        with database.get_database_connection() as connection:
            connection.execute("UPDATE synthetic_refresh_behavior SET mode='blocked' WHERE organization_id=1")
        started=time.monotonic();response=self.get(self.testing_port,'/company-financials?refresh=true').json()
        state=self.wait(response,timeout=18)
        self.assertEqual(state['refresh']['status'],'timed_out');self.assertLess(time.monotonic()-started,18)
        self.assertEqual(self.get(self.testing_port,'/company-financials').json()['rows'],original)

    def test_browser_disconnect_does_not_cancel_or_duplicate_execution(self):
        import socket
        # Send a complete request and close before reading its acknowledgment.
        connection=socket.create_connection(('127.0.0.1',self.testing_port))
        connection.sendall(b'GET /company-financials?refresh=true HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer org:1\r\nConnection: close\r\n\r\n')
        connection.close()
        end=time.monotonic()+5
        while True:
            with database.get_database_connection() as c:
                claimed=c.execute('SELECT execution_id FROM report_refresh_state').fetchone()
            if claimed: break
            self.assertLess(time.monotonic(),end);time.sleep(.02)
        response=self.get(self.testing_port,'/company-financials?refresh=true').json()
        self.assertEqual(response['refresh']['execution_id'],str(claimed['execution_id']))
        self.assertEqual(self.wait(response)['refresh']['status'],'succeeded')
        with database.get_database_connection() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) AS n FROM synthetic_provider_calls').fetchone()['n'],1)

    def test_executor_interruption_allows_safe_recovery(self):
        with database.get_database_connection() as c:
            c.execute('UPDATE synthetic_refresh_behavior SET delay=4 WHERE organization_id=1')
        response=self.get(self.testing_port,'/company-financials?refresh=true').json()
        end=time.monotonic()+10
        while True:
            with database.get_database_connection() as c:
                child=c.execute('SELECT pid FROM synthetic_provider_calls LIMIT 1').fetchone()
            if child: break
            self.assertLess(time.monotonic(),end);time.sleep(.05)
        os.kill(child['pid'],signal.SIGKILL)
        self.assertEqual(self.wait(response)['refresh']['status'],'failed')
        with database.get_database_connection() as c:
            c.execute('UPDATE synthetic_refresh_behavior SET delay=.1 WHERE organization_id=1')
        recovered=self.get(self.testing_port,'/company-financials?refresh=true').json()
        self.assertNotEqual(recovered['refresh']['execution_id'],response['refresh']['execution_id'])
        self.assertEqual(self.wait(recovered)['refresh']['status'],'succeeded')

    def test_optimized_worker_and_web_share_maintenance_advisory_lock(self):
        ready=self.ctx.Event();release=self.ctx.Event();out=self.ctx.Queue()
        process=self.ctx.Process(target=synthetic_maintenance_worker,args=(self.url,ready,release,out))
        process.start()
        try:
            self.assertTrue(ready.wait(10))
            # Invoke the same owned path used by Home's automatic missing-total fallback.
            row,_=store.claim('maintenance_total',{},1,'main',manual=True)
            child=self.ctx.Process(target=execute_in_process,args=(self.url,row))
            child.start();child.join(10);self.assertEqual(child.exitcode,0)
            self.assertEqual(store.read(row['report_key'])['status'],'failed')
            with database.get_database_connection() as c:
                self.assertEqual(c.execute('SELECT COUNT(*) AS n FROM synthetic_provider_calls').fetchone()['n'],1)
            release.set();process.join(10);self.assertEqual(process.exitcode,0)
            self.assertEqual(out.get(timeout=2)['total'],'idle')
            with database.get_database_connection() as c:
                self.assertEqual(c.execute('SELECT value FROM maintenance_total_account_snapshot').fetchone()['value'],42)
        finally:
            release.set()
            if process.is_alive():process.terminate();process.join(5)

    def test_refresh_survives_short_acknowledgment_budget(self):
        with database.get_database_connection() as c:
            c.execute('UPDATE synthetic_refresh_behavior SET delay=11 WHERE organization_id=1')
        response=self.get(self.testing_port,'/company-financials?refresh=true').json()
        state=self.wait(response,timeout=18)
        self.assertEqual(state['refresh']['status'],'succeeded')

    def test_web_restart_interrupts_refresh_without_losing_saved_payload(self):
        first=self.get(self.testing_port,'/company-financials?refresh=true').json();self.wait(first)
        saved=self.get(self.testing_port,'/company-financials').json()['rows']
        with database.get_database_connection() as c:
            c.execute('UPDATE synthetic_refresh_behavior SET delay=8 WHERE organization_id=1')
        active=self.get(self.testing_port,'/company-financials?refresh=true').json()
        process=self.servers[1];process.terminate();process.join(8)
        self.assertIn(process.exitcode,(0,-signal.SIGTERM))
        state=self.wait(active,port=self.optimized_port)
        self.assertEqual(state['refresh']['status'],'interrupted')
        replacement=self.ctx.Process(target=synthetic_web,args=(self.url,self.testing_port,'testing'))
        self.servers[1]=replacement;replacement.start()
        end=time.monotonic()+12
        while True:
            try:
                if self.get(self.testing_port,'/').status_code==200:break
            except httpx.HTTPError: pass
            self.assertLess(time.monotonic(),end);time.sleep(.1)
        self.assertEqual(self.get(self.testing_port,'/company-financials').json()['rows'],saved)
        with database.get_database_connection() as c:
            c.execute('UPDATE synthetic_refresh_behavior SET delay=.1 WHERE organization_id=1')
        recovered=self.get(self.testing_port,'/company-financials?refresh=true').json()
        self.assertEqual(self.wait(recovered)['refresh']['status'],'succeeded')


class SchemaMigrationTest(unittest.TestCase):
    def test_additive_migration_is_explicit_and_checks_database_identity(self):
        isolated=temporary_database();isolated.start();self.addCleanup(isolated.stop)
        from .workers.report_refresh_schema import main
        with database._connect() as c:
            dbname=c.info.dbname
            c.execute('DROP TABLE report_refresh_state')
        self.assertEqual(main([]),2)
        self.assertEqual(main(['--apply','--expected-database','wrong','--expected-schema',isolated._schema]),2)
        self.assertEqual(main(['--apply','--expected-database',dbname,'--expected-schema',isolated._schema]),0)
        self.assertEqual(main([]),0)

