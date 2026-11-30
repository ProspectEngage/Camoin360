"""Release regression cases: synthetic providers; disposable PostgreSQL only."""
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from . import database, main
from .routes import auth
from .services import dynamics, surveys
from .services.cache import AsyncStaleCache
from .testing_support import temporary_database


class ReportPolicyCoverageTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"BACKGROUND_PROCESSING_PROFILE": "testing", "BACKGROUND_PROCESSING_ENABLED": "false"})
        env.start(); self.addCleanup(env.stop)

    async def test_survey_navigation_retains_saved_report_without_provider_calls(self):
        saved = {"total": 1, "rows": [{"id": "synthetic", "survey_date": "2026-11-01"}]}
        with patch.object(surveys, "_saved_survey_report", saved), patch.object(surveys, "get_access_token", AsyncMock()) as token:
            report = await surveys.get_completed_surveys()
            self.assertEqual(report["rows"], saved["rows"])
            self.assertIn("stale", report["warning"])
            token.assert_not_awaited()
        with patch.object(surveys, "_saved_survey_report", None), patch.object(surveys, "get_access_token", AsyncMock()) as token:
            with self.assertRaises(HTTPException) as raised:
                await surveys.get_completed_surveys()
            self.assertEqual(raised.exception.status_code, 409)
            token.assert_not_awaited()

    async def test_qualified_lead_navigation_is_quiet_and_scoped_to_exact_report(self):
        key = (2026, None, 1000, json.dumps({"quarter": 4}, sort_keys=True))
        saved = {"data": [{"id": "synthetic"}], "total_count": 1}
        with patch.object(dynamics, "_PE_QUALIFIED_REPORT_CACHE", {key: saved}), patch.object(dynamics, "get_access_token", AsyncMock()) as token:
            report = await dynamics.get_pe_qualified_leads(year=2026, reporting_filters={"quarter": 4})
            self.assertEqual(report["data"], saved["data"])
            with self.assertRaises(HTTPException):
                await dynamics.get_pe_qualified_leads(year=2025, reporting_filters={"quarter": 4})
            token.assert_not_awaited()

    async def test_explicit_refresh_can_load_but_failure_preserves_saved_survey_report(self):
        saved = {"rows": [{"id": "previous"}], "total": 1}
        with patch.object(surveys, "_saved_survey_report", saved), patch.object(surveys, "API_URL", "https://example.test"), patch.object(surveys, "get_access_token", AsyncMock(side_effect=RuntimeError("synthetic provider outage"))) as token:
            with self.assertRaises(RuntimeError):
                await surveys.get_completed_surveys(force_refresh=True)
            token.assert_awaited_once()
            self.assertIs(surveys._saved_survey_report, saved)

    async def test_simultaneous_explicit_cache_refreshes_share_completed_work(self):
        cache = AsyncStaleCache()
        cache._store("report", {"value": 1}, 60, 60)
        entered, release = asyncio.Event(), asyncio.Event()
        async def load():
            entered.set()
            await release.wait()
            return {"value": 2}
        loader = AsyncMock(side_effect=load)
        first = asyncio.create_task(cache.get("report", loader, ttl_seconds=60, stale_seconds=60, force_refresh=True))
        await entered.wait()
        second = asyncio.create_task(cache.get("report", loader, ttl_seconds=60, stale_seconds=60, force_refresh=True))
        await asyncio.sleep(0)
        release.set()
        self.assertEqual(await asyncio.gather(first, second), [{"value": 2}, {"value": 2}])
        loader.assert_awaited_once()
        # A later intentional refresh still performs new work.
        await cache.get("report", loader, ttl_seconds=60, stale_seconds=60, force_refresh=True)
        self.assertEqual(loader.await_count, 2)


class ReportRouteAuthorizationTest(unittest.TestCase):
    def test_new_manual_actions_keep_authentication_and_module_authorization(self):
        from contextlib import ExitStack
        from .routes import accounts, surveys as survey_routes
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"BACKGROUND_PROCESSING_PROFILE": "testing", "BACKGROUND_PROCESSING_ENABLED": "false"}))
            def user(token):
                return {"role": "user", "modules": ["prospecting"] if token == "prospecting" else ["management"]}
            stack.enter_context(patch.object(main, "get_user_from_token", side_effect=user))
            stack.enter_context(patch.object(auth, "get_user_from_token", side_effect=user))
            lead = stack.enter_context(patch.object(accounts, "get_pe_qualified_leads", AsyncMock(return_value={"data": []})))
            survey = stack.enter_context(patch.object(survey_routes, "get_completed_surveys", AsyncMock(return_value={"rows": []})))
            from .testing_support import running_refresh_row
            from .services import report_refresh
            stack.enter_context(patch.object(report_refresh.store, "read", return_value=None))
            submit = stack.enter_context(patch.object(report_refresh, "submit", AsyncMock(return_value=(running_refresh_row(), False))))
            client = TestClient(main.app); self.addCleanup(client.close)
            self.assertEqual(client.get("/pe-qualified-leads?refresh=true").status_code, 401)
            self.assertEqual(client.get("/pe-qualified-leads?refresh=true", headers={"Authorization": "Bearer management"}).status_code, 403)
            self.assertEqual(client.get("/pe-qualified-leads?refresh=true", headers={"Authorization": "Bearer prospecting"}).status_code, 202)
            self.assertEqual(submit.await_args.args[0], "qualified")
            self.assertFalse(lead.await_args.kwargs.get("force_refresh", False))
            self.assertEqual(client.get("/surveys/completed?refresh=true").status_code, 401)
            self.assertEqual(client.get("/surveys/completed?refresh=true", headers={"Authorization": "Bearer prospecting"}).status_code, 403)
            self.assertEqual(client.get("/surveys/completed?refresh=true", headers={"Authorization": "Bearer management"}).status_code, 202)
            self.assertEqual(submit.await_args.args[0], "surveys")
            survey.assert_awaited_once_with()


class ProviderFailurePreservationTest(unittest.IsolatedAsyncioTestCase):
    async def test_partial_website_provider_failure_preserves_durable_and_memory_data(self):
        isolated = temporary_database(); isolated.start(); self.addCleanup(isolated.stop)
        saved = {"months": [{"visitors": 42}], "updated_at": "2026-11-01T00:00:00+00:00", "visitors_source": "Google Analytics 4 sessions"}
        with database.get_database_connection() as connection:
            connection.execute("INSERT INTO marketing_metrics_cache (range_key,payload,status,last_completed_at) VALUES (?,?,?,?)", ("since_2022", json.dumps(saved), "idle", saved["updated_at"]))
        memory = {"data": {"since_2022": saved}, "expires_at": 0}
        client = AsyncMock(); client.__aenter__.return_value = client
        with patch.object(dynamics, "_MARKETING_METRICS_CACHE", memory), patch.object(dynamics, "get_access_token", AsyncMock(return_value="synthetic")), patch.object(dynamics.httpx, "AsyncClient", return_value=client), patch.object(dynamics, "_fetch_ga4_total_site_traffic", AsyncMock(side_effect=RuntimeError("synthetic GA failure"))), patch.object(dynamics, "_fetch_target_industry_naics_codes", AsyncMock(side_effect=RuntimeError("synthetic Dynamics failure"))):
            with self.assertRaisesRegex(RuntimeError, "previous saved data preserved"):
                await dynamics.refresh_website_visit_metrics_cache(force_refresh=True)
            result = dynamics.get_website_visit_metrics()
            self.assertEqual(result["months"], saved["months"])
            self.assertEqual(result["updated_at"], saved["updated_at"])
            self.assertEqual(result["sync"]["status"], "error")
            self.assertEqual(result["sync"]["last_completed_at"], saved["updated_at"])
            self.assertEqual(memory["data"]["since_2022"], saved)
            self.assertEqual(memory["expires_at"], 0)
            client.get.assert_not_awaited()


class ReleaseBlockerRegressionTest(unittest.IsolatedAsyncioTestCase):
    """Deadline and shared SQL ownership regressions."""

    async def test_quickbooks_rejects_a_day_long_retry_delay(self):
        import httpx
        from .services import quickbooks
        client = AsyncMock()
        request = httpx.Request("GET", "https://example.test/report")
        client.get.side_effect = [httpx.Response(429, headers={"Retry-After": "86400"}, request=request), httpx.Response(200, json={"synthetic": True}, request=request)]
        config = {"base_url": "https://example.test", "realm_id": "synthetic", "minor_version": "75"}
        with patch.object(quickbooks.asyncio, "sleep", AsyncMock()) as sleep:
            from .refresh_limits import RefreshLimitExceeded
            with self.assertRaises(RefreshLimitExceeded):
                await quickbooks._fetch_report(client, config, "synthetic", "ProfitAndLoss", {})
            sleep.assert_not_awaited()

    async def test_service_line_refresh_uses_shared_sql_ownership(self):
        from .services import report_refresh_store as store
        isolated = temporary_database(); isolated.start(); self.addCleanup(isolated.stop)
        first, owned = await asyncio.to_thread(store.claim, 'service_marketing', {}, 1, 'management', manual=True)
        self.assertTrue(owned)
        duplicate, owned = await asyncio.to_thread(store.claim, 'service_marketing', {}, 1, 'management', manual=True)
        self.assertFalse(owned)
        self.assertEqual(first['execution_id'], duplicate['execution_id'])
