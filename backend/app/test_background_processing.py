"""Synthetic policy tests. No provider dispatch or production database access."""
import asyncio
import os
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

from .background_processing import BackgroundProcessingConfig, SWITCHES, maintenance_cadence
from . import main
from .testing_support import running_refresh_row
from .services import report_refresh
from .routes import accounts, marketing, maintenance, auth
from .services import dynamics, newsletter, maintenance_total, quickbooks, economic_indicators, harvest
from .services.cache import AsyncStaleCache
from .services.maintenance_observations import MaintenanceConfig
from .workers import maintenance_refresh as worker

TESTING = {"BACKGROUND_PROCESSING_PROFILE": "testing", **{name: "false" for name in SWITCHES}}


class ConfigurationTest(unittest.TestCase):
    def test_legacy_production_defaults(self):
        config = BackgroundProcessingConfig.from_env({})
        self.assertEqual(config.profile, "production")
        self.assertTrue(all(getattr(config, key) for key in ("enabled", "newsletter_scheduler", "auto_cache_refresh", "automatic_enrichment", "frontend_polling")))

    def test_testing_defaults_and_global_veto(self):
        config = BackgroundProcessingConfig.from_env({"BACKGROUND_PROCESSING_PROFILE": "testing"})
        self.assertFalse(config.enabled)
        for name in SWITCHES[1:]:
            with self.subTest(name=name):
                values = {key: "true" for key in SWITCHES}
                values["BACKGROUND_PROCESSING_ENABLED"] = "false"
                config = BackgroundProcessingConfig.from_env(values)
                self.assertFalse(any((config.newsletter_scheduler, config.auto_cache_refresh, config.automatic_enrichment, config.frontend_polling)))

    def test_testing_requires_global_and_child_opt_in(self):
        config = BackgroundProcessingConfig.from_env({"BACKGROUND_PROCESSING_PROFILE": "testing", "BACKGROUND_PROCESSING_ENABLED": "true"})
        self.assertTrue(config.enabled)
        self.assertFalse(config.auto_cache_refresh)
        config = BackgroundProcessingConfig.from_env({"BACKGROUND_PROCESSING_PROFILE": "testing", "BACKGROUND_PROCESSING_ENABLED": "true", "AUTO_CACHE_REFRESH_ENABLED": "true"})
        self.assertTrue(config.auto_cache_refresh)

    def test_validation_never_logs_invalid_values(self):
        for name in SWITCHES:
            for value in ("", "yes", "1", "secret-value"):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError) as raised:
                    BackgroundProcessingConfig.from_env({name: value})
                self.assertNotIn("secret-value", str(raised.exception))
        with self.assertRaises(ValueError):
            BackgroundProcessingConfig.from_env({"BACKGROUND_PROCESSING_PROFILE": "unknown"})

    def test_optimized_schedule_and_override_consistency(self):
        with patch.dict(os.environ, {"BACKGROUND_PROCESSING_PROFILE": "optimized"}, clear=True):
            config = MaintenanceConfig.from_env()
            self.assertEqual((config.discovery_seconds, config.today_seconds, config.total_seconds), (900, 3600, 86400))
            self.assertEqual((worker.WorkerConfig.from_env().reconcile_seconds, worker.WorkerConfig.from_env().data_health_seconds), (86400, 86400))
            with patch.dict(os.environ, {"MAINTENANCE_DISCOVERY_SECONDS": "1800", "MAINTENANCE_DATA_HEALTH_SECONDS": "3600"}):
                self.assertEqual(MaintenanceConfig.from_env().discovery_seconds, 1800)
                self.assertEqual(maintenance_cadence("data_health_seconds"), 3600)
                self.assertEqual(worker.WorkerConfig.from_env().data_health_seconds, 3600)

    def test_environment_schedules_reject_unsafe_cadences_in_services_and_worker(self):
        for name in ("DISCOVERY", "TODAY", "TOTAL"):
            with patch.dict(os.environ, {f"MAINTENANCE_{name}_SECONDS": "0"}, clear=True):
                with self.assertRaises(ValueError):
                    MaintenanceConfig.from_env()
        with patch.dict(os.environ, {"MAINTENANCE_DATA_HEALTH_SECONDS": "999999"}, clear=True):
            with self.assertRaises(ValueError):
                worker.WorkerConfig.from_env()


class DisabledProcessingTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        policy = patch.dict(os.environ, TESTING)
        policy.start(); self.addCleanup(policy.stop)

    async def test_worker_exits_without_initialization_or_cycle(self):
        with patch.object(worker, "_initialize", AsyncMock()) as initialize, patch.object(worker, "run_cycle", AsyncMock()) as cycle:
            self.assertEqual(await worker.run_worker(install_signals=False), 0)
            self.assertEqual(await worker.run_worker(once=True, install_signals=False), 0)
            initialize.assert_not_awaited(); cycle.assert_not_awaited()

    async def test_direct_cycle_cannot_bypass_global_policy(self):
        with patch.object(worker.observations, "_refresh_lock") as lock:
            self.assertEqual(await worker.run_cycle(), {"status": "disabled", "tasks": {}})
            lock.assert_not_called()

    async def test_explicit_bounded_operator_run_is_allowed(self):
        with patch.object(worker, "_initialize", AsyncMock(return_value={"status": "idle"})) as initialize, patch.object(worker, "run_cycle", AsyncMock(return_value={"status": "idle"})) as cycle:
            self.assertEqual(await worker.run_worker(once=True, manual=True, install_signals=False), 0)
            initialize.assert_awaited_once(); cycle.assert_awaited_once()
            self.assertTrue(cycle.await_args.kwargs["manual"])
        with self.assertRaises(ValueError):
            await worker.run_worker(manual=True, install_signals=False)

    async def test_disabled_scheduler_and_read_side_catchup(self):
        with patch.object(newsletter, "capture_if_due", AsyncMock()) as capture, patch.object(newsletter, "read_snapshots", return_value=[]):
            await newsletter.run_snapshot_scheduler()
            result = await newsletter.get_newsletter_metrics()
            self.assertEqual(result["snapshots"], [])
            self.assertIn("disabled", result["warning"])
            capture.assert_not_awaited()
            await newsletter.get_newsletter_metrics(manual=True)
            capture.assert_awaited_once()

    async def test_lifespan_does_not_create_newsletter_task(self):
        connection = MagicMock()
        connection.__enter__.return_value.execute.return_value.fetchone.return_value = None
        with patch.object(main, "get_auth_database_connection", return_value=connection), patch.object(main, "verify_application_users_schema"), patch.object(main, "require_auth_configuration"), patch.object(main, "run_snapshot_scheduler", AsyncMock()) as scheduler:
            async with main.lifespan(main.app):
                pass
            scheduler.assert_not_called()

    async def test_invalid_policy_fails_lifespan_before_database(self):
        with patch.dict(os.environ, {"AUTO_CACHE_REFRESH_ENABLED": "bad"}), patch.object(main, "get_auth_database_connection") as db:
            with self.assertRaises(ValueError):
                async with main.lifespan(main.app):
                    pass
            db.assert_not_called()

    async def test_automatic_enrichment_dispatch_is_disabled_at_service_boundary(self):
        with patch.object(dynamics, "get_account", AsyncMock()) as read, patch.object(dynamics, "enrich_with_seamless", AsyncMock()) as provider:
            result = await dynamics.enrich_one_account("synthetic-account")
            self.assertEqual(result["status"], "disabled")
            self.assertFalse(result["retryable"])
            read.assert_not_awaited(); provider.assert_not_awaited()

    async def test_total_fallback_and_metrics_refresh_do_not_start(self):
        with patch.object(maintenance_total, "MaintenanceDynamicsClient") as client, patch.object(dynamics.asyncio, "create_task") as task:
            self.assertIsNone((await maintenance_total.missing_total_snapshot())["snapshot"])
            dynamics.start_data_quality_refresh()
            client.assert_not_called(); task.assert_not_called()

    async def test_home_missing_total_keeps_unknown_without_fallback(self):
        result = {"metrics": {"total_dynamics_accounts": {"value": None}}, "warnings": ["Total Account snapshot is unavailable."]}
        with patch.object(maintenance, "read_home", return_value=result), patch.object(maintenance, "read_home_refresh_version", return_value="test"), patch.object(maintenance, "missing_total_snapshot", AsyncMock()) as fallback:
            from fastapi import Response
            actual = await maintenance.home(Response(), days=14, view="recent", limit=25, cursor="synthetic")
            self.assertIsNone(actual["metrics"]["total_dynamics_accounts"]["value"])
            self.assertIn("unavailable", actual["warnings"][0])
            fallback.assert_not_awaited()

    async def test_stale_cache_is_preserved_without_loader_and_manual_refresh_still_runs(self):
        cache = AsyncStaleCache()
        cache._store("saved", {"value": 42}, -10, -5)
        loader = AsyncMock(return_value={"value": 43})
        self.assertEqual(await cache.get("saved", loader, ttl_seconds=10, stale_seconds=0, allow_refresh=False), {"value": 42})
        with self.assertRaises(HTTPException) as error:
            await cache.get("missing", loader, ttl_seconds=10, stale_seconds=0, allow_refresh=False)
        self.assertEqual(error.exception.status_code, 409)
        loader.assert_not_awaited()
        self.assertEqual(await cache.get("saved", loader, ttl_seconds=10, stale_seconds=0, allow_refresh=False, force_refresh=True), {"value": 43})
        loader.assert_awaited_once()

    async def test_stale_background_cache_does_not_start_task(self):
        cache = AsyncStaleCache()
        cache._store("saved", 42, -1, 60)
        loader = AsyncMock()
        self.assertEqual(await cache.get("saved", loader, ttl_seconds=10, stale_seconds=60), 42)
        await asyncio.sleep(0)
        loader.assert_not_awaited()

    async def test_historical_reports_require_manual_action_on_cold_cache_and_keep_saved_data(self):
        for function, name in [(dynamics.get_project_creation_metrics, "_PROJECT_METRICS_CACHE"), (dynamics.get_rfp_success_rate_metrics, "_RFP_SUCCESS_RATE_CACHE"), (dynamics.get_service_line_financial_metrics, "_SERVICE_LINE_FINANCIALS_CACHE"), (dynamics.get_sales_outlook_metrics, "_SALES_OUTLOOK_CACHE"), (dynamics.get_sales_outlook_rfp_metrics, "_SALES_OUTLOOK_RFP_CACHE"), (dynamics.get_contract_backlog_metrics, "_CONTRACT_BACKLOG_CACHE"), (dynamics.get_account_sector_counts, "_SUMMARY_CACHE")]:
            with self.subTest(function=function.__name__), patch.object(dynamics, name, {"data": None, "expires_at": 0}), patch.object(dynamics, "get_access_token", AsyncMock()) as token:
                with self.assertRaises(HTTPException) as error:
                    await function()
                self.assertEqual(error.exception.status_code, 409)
                token.assert_not_awaited()
                getattr(dynamics, name)["data"] = {"months": [{"value": 42}]}
                result = await function()
                self.assertEqual(result["months"], [{"value": 42}])
                self.assertIn("stale", result["warning"])
                token.assert_not_awaited()

    async def test_quickbooks_and_fred_preserve_cached_data_and_explicit_load(self):
        for module, function, loader_name, cache in [(quickbooks, quickbooks.get_company_financials, "_load_live_financials", {"financials_by_organization": {1: {"data": {"rows": [42]}}}}), (economic_indicators, economic_indicators.get_economic_indicators, "_load_live_indicators", {"data": {"rows": [42]}})]:
            with self.subTest(module=module.__name__), patch.object(module, "_cache", cache), patch.object(module, loader_name, AsyncMock(return_value={"rows": [43]})) as loader:
                self.assertEqual((await function())["rows"], [42])
                loader.assert_not_awaited()
                self.assertEqual((await function(force_refresh=True))["rows"], [43])
                loader.assert_awaited_once()


class RoutePolicyTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {**TESTING, "POWER_AUTOMATE_API_KEY": "synthetic-machine-key"}))
        self.stack.enter_context(patch.object(main, "get_user_from_token", return_value={"role": "admin", "modules": []}))
        self.stack.enter_context(patch.object(auth, "get_user_from_token", return_value={"role": "admin", "modules": []}))
        self.stack.enter_context(patch.object(report_refresh.store, "read", return_value=None))
        self.submit = self.stack.enter_context(patch.object(report_refresh, "submit", AsyncMock(return_value=(running_refresh_row(), False))))
        self.client = TestClient(main.app); self.addCleanup(self.client.close)
        self.headers = {"Authorization": "Bearer synthetic-token"}

    def test_disabled_machine_delivery_is_terminal_and_has_no_history_or_provider_work(self):
        with patch.object(accounts, "automatic_enrichment_request") as history, patch.object(accounts, "enrich_one_account", AsyncMock()) as enrich:
            response = self.client.post("/accounts/enrich-one/synthetic", headers={"x-api-key": "synthetic-machine-key"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["status"], "disabled")
            self.assertIsNone(response.json()["account_name"])
            self.assertEqual(response.json()["skipped_reason"], "Automatic enrichment is disabled.")
            self.assertFalse(response.json()["retryable"])
            history.assert_not_called(); enrich.assert_not_awaited()
            self.assertEqual(self.client.post("/accounts/enrich-one/synthetic").status_code, 401)

    def test_sanitized_policy_is_authenticated(self):
        self.assertEqual(self.client.get("/processing-config").status_code, 401)
        response = self.client.get("/processing-config", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["frontend_polling_enabled"])
        self.assertEqual(set(response.json()), {"profile", "background_processing_enabled", "auto_cache_refresh_enabled", "frontend_polling_enabled"})

    def test_legacy_metrics_refresh_preserves_enabled_and_saved_only_policy(self):
        from .routes import metrics
        with patch.object(metrics,'load_usage',return_value={}), patch.object(metrics,'load_metrics',return_value={}), patch.object(metrics,'get_cached_accounts_data_quality',return_value=[]), patch.object(metrics,'start_data_quality_refresh') as raw:
            self.assertEqual(self.client.get('/metrics',headers=self.headers).status_code,200)
            self.submit.assert_not_awaited()
            with patch.dict(os.environ,{name:'true' for name in SWITCHES}):
                response=self.client.get('/metrics',headers=self.headers)
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.json()['refresh']['status'],'running')
                self.assertEqual(self.submit.await_args.args[:2],('legacy_metrics',{}))
                self.submit.reset_mock()
                self.assertEqual(self.client.get('/metrics',headers={**self.headers,'X-Report-Saved-Only':'true'}).status_code,200)
                self.submit.assert_not_awaited()
            raw.assert_not_called()

    def test_saved_newsletter_metadata_follows_current_profile(self):
        row=running_refresh_row('newsletter')
        row.update(status='succeeded',last_success_at=row['observed_at'],
                   payload={'snapshots':[], 'automatic_updates_enabled':False,'next_snapshot_at':None})
        with patch.object(report_refresh.store,'read',return_value=row):
            for enabled in (True,False):
                with patch.dict(os.environ,{'BACKGROUND_PROCESSING_PROFILE':'optimized' if enabled else 'testing',
                                           **{name:str(enabled).lower() for name in SWITCHES}}):
                    body=self.client.get('/marketing/newsletter-subscribers',headers=self.headers).json()
                    self.assertEqual(body['automatic_updates_enabled'],enabled)
                    self.assertEqual(body['next_snapshot_at'] is not None,enabled)
        self.submit.assert_not_awaited()

    def test_saved_marketing_navigation_is_quiet_and_explicit_refresh_completes(self):
        for url, reader, refresher in [("/marketing/seo-results", "get_search_console_metrics", "refresh_search_console_metrics_cache"), ("/marketing/website-visits", "get_website_visit_metrics", "refresh_website_visit_metrics_cache"), ("/marketing/service-line-metrics", "get_service_line_marketing_metrics", "refresh_service_line_marketing_metrics_cache")]:
            saved = {"months": [{"value": 42}], "sync": {"status": "idle", "is_stale": True}}
            with self.subTest(url=url), patch.object(marketing, reader, return_value=saved), patch.object(marketing, refresher, AsyncMock()) as refresh:
                response = self.client.get(url, headers=self.headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["months"], [{"value": 42}])
                self.assertTrue(response.json()["sync"]["is_stale"])
                refresh.assert_not_awaited()
                self.assertEqual(self.client.get(url + "?refresh=true", headers=self.headers).status_code, 202)
                self.assertTrue(self.submit.await_args.kwargs["manual"])
                refresh.assert_not_awaited()

    def test_manual_selected_enrichment_and_search_remain_available(self):
        with patch.object(accounts, "enrich_selected_accounts", AsyncMock(return_value={"processed": 1, "updated": 0, "results": []})) as enrich, patch.object(accounts, "invalidate_account_endpoint_caches"), patch.object(accounts, "search_accounts_data_quality_from_dynamics", AsyncMock(return_value={"data": []})) as search:
            self.assertEqual(self.client.post("/accounts/enrichment-run", headers=self.headers, json={"account_ids": ["synthetic"], "fields_to_update": ["websiteurl"]}).status_code, 200)
            enrich.assert_awaited_once()
            self.assertEqual(self.client.get("/accounts/data-quality/search", headers=self.headers).status_code, 200)
            search.assert_awaited_once()
            self.assertEqual(self.client.post("/accounts/enrichment-run", json={"account_ids": ["synthetic"], "fields_to_update": ["websiteurl"]}).status_code, 401)

    def test_manual_marketing_refresh_uses_canonical_owner_instead_of_legacy_status(self):
        for url, reader, refresher in [("/marketing/seo-results", "get_search_console_metrics", "refresh_search_console_metrics_cache"), ("/marketing/website-visits", "get_website_visit_metrics", "refresh_website_visit_metrics_cache"), ("/marketing/service-line-metrics", "get_service_line_marketing_metrics", "refresh_service_line_marketing_metrics_cache")]:
            with self.subTest(url=url), patch.object(marketing, reader, return_value={"sync": {"status": "syncing", "is_stale": True}}), patch.object(marketing, refresher, AsyncMock()) as refresh:
                self.assertEqual(self.client.get(url + "?refresh=true", headers=self.headers).status_code, 202)
                refresh.assert_not_awaited()

    def test_data_quality_cache_reads_and_manual_refresh_preserve_scope_and_limits(self):
        saved = {"data": [{"accountid": "synthetic"}], "count": 1, "total_count": 1, "sync": {"status": "idle", "is_stale": True}}
        with patch.object(accounts, "get_accounts_data_quality_page", return_value=saved) as read, patch.object(accounts, "refresh_accounts_data_quality_cache", AsyncMock()) as refresh:
            response = self.client.get("/accounts/data-quality?page_size=25&search=Acme", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["data"], saved["data"])
            refresh.assert_not_awaited()
            response = self.client.get("/accounts/data-quality?page_size=25&search=Acme&refresh=true", headers=self.headers)
            self.assertEqual(response.status_code, 202)
            self.assertEqual(self.submit.await_args.args[:2], ("legacy_quality", {}))
            refresh.assert_not_awaited()
            self.assertEqual(read.call_args.kwargs["search"], "Acme")
            self.assertEqual(read.call_args.kwargs["page_size"], 25)
            self.assertEqual(self.client.get("/accounts/data-quality?page_size=251&refresh=true", headers=self.headers).status_code, 422)
            self.assertEqual(self.client.get("/accounts/data-quality?refresh=true").status_code, 401)
            self.assertEqual(refresh.await_count, 0)

    def test_harvest_saved_report_navigation_and_manual_refresh(self):
        saved = {"employees": [{"name": "Synthetic"}], "sync": {"status": "idle", "is_stale": True}}
        with patch.object(marketing, "get_employee_weekly_hours", return_value=saved), patch.object(marketing, "run_employee_weekly_hours_refresh") as refresh:
            self.assertEqual(self.client.get("/productivity/employee-hours?year=2026", headers=self.headers).json()["employees"], saved["employees"])
            refresh.assert_not_called()
            self.assertEqual(self.client.get("/productivity/employee-hours?year=2026&refresh=true", headers=self.headers).status_code, 202)
            self.assertEqual(self.submit.await_args.args[:2], ("employee", {"year": 2026}))
            refresh.assert_not_called()


class ExplicitRefreshProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_metrics_uses_saved_mirror_after_executor_memory_is_lost(self):
        from .testing_support import temporary_database
        isolated = temporary_database(); isolated.start(); self.addCleanup(isolated.stop)
        account = {'accountid':'synthetic', 'name':'Saved Company', 'websiteurl':'https://synthetic.invalid'}
        with patch.object(dynamics, '_fetch_accounts_data_quality_from_dynamics', AsyncMock(return_value=[account])):
            await dynamics.refresh_accounts_data_quality_cache(force_refresh=True)
        with patch.object(dynamics, '_DATA_QUALITY_CACHE', {'data':None}):
            self.assertEqual(dynamics.get_cached_accounts_data_quality()[0]['name'], 'Saved Company')

    async def test_explicit_data_quality_refresh_bypasses_fresh_memory_cache(self):
        import time
        import httpx
        cached = {"data": [{"accountid": "old"}], "limit": None, "expires_at": time.time() + 300}
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.get.return_value = httpx.Response(200, json={"value": [{"accountid": "new"}]})
        with patch.object(dynamics, "_DATA_QUALITY_CACHE", cached), patch.object(dynamics, "get_access_token", AsyncMock(return_value="synthetic")), patch.object(dynamics.httpx, "AsyncClient", return_value=client):
            self.assertEqual((await dynamics._fetch_accounts_data_quality_from_dynamics())[0]["accountid"], "old")
            client.get.assert_not_awaited()
            self.assertEqual((await dynamics._fetch_accounts_data_quality_from_dynamics(force_refresh=True))[0]["accountid"], "new")
            client.get.assert_awaited_once()

    async def test_explicit_website_refresh_forwards_bypass_and_persists_result(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        with patch.object(dynamics, "get_database_connection", return_value=connection), patch.object(dynamics, "_load_website_visit_metrics_from_dynamics", AsyncMock(return_value={"months": [42]})) as loader, patch.object(dynamics, "get_website_visit_metrics", return_value={"months": [42]}):
            result = await dynamics.refresh_website_visit_metrics_cache("since_2022", force_refresh=True)
            loader.assert_awaited_once_with("since_2022", force_refresh=True)
            self.assertEqual(result["months"], [42])
            self.assertGreaterEqual(connection.execute.call_count, 2)
