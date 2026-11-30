# Background processing optimization — Phase 1

The [release blocker remediation assessment](#phase-1-release-blocker-remediation) below is the current release authority. Earlier implementation/review sections are retained as historical evidence; their NO-GO, synchronous refresh contracts, and no-migration statements are superseded by that assessment.

## Scope and implementation

Branch: `feature/background-processing-optimization`, based on clean local `main`
commit `2a5343b85c61cf94194f5b138ed08eb746c1ec08`, which includes the current
merged development work. The local `dev` branch was older. No remote fetch,
push, merge, deployment, live integration request, production database access,
Render change, environment-file change, or Power Automate change was performed.

Phase 1 adds a shared backend policy (`backend/app/background_processing.py`),
three explicit profiles, hierarchical controls, and optimized maintenance
schedules. Web startup validates policy before database verification. Every
unattended switch is vetoed by a false global switch. Intervals are never used
as disable switches, and credentials retain their authentication purpose.

The existing maintenance pagination, persisted watermarks/cursors, page and
request budgets, observation retention, transaction boundaries, advisory locks,
shutdown behavior, and incomplete-work recovery remain intact. Disabling work
does not clear or finalize pending intervals. A later enabled cycle resumes
incomplete work even if the new successful-refresh cadence is longer.

Authenticated `/processing-config` exposes only effective profile/global/cache/
polling policy. The browser reads it before mounting authenticated dashboards.
This makes backend `FRONTEND_POLLING_ENABLED` effective without requiring a
Vercel environment change. Failure to retrieve policy pauses browser polling;
server policy remains authoritative for backend work. Settings are read once
per authenticated dashboard mount; restart/reload after configuration changes.

The original implementation did not add distributed refresh ownership. The release blocker remediation now adds one PostgreSQL state/payload table, finite isolated report execution, ownership fencing, and bounded browser status polling. There is no new paid infrastructure service, pooling layer, credit ledger, or Phase 2 implementation.

## Profiles and policy variables

Boolean values accept only case-insensitive `true` / `false`, with surrounding
whitespace ignored. Empty strings, `0`, `1`, `yes`, and arbitrary values fail
validation. Errors identify the setting without echoing its supplied value.

| Setting | Production default | Testing default | Optimized default |
| --- | --- | --- | --- |
| `BACKGROUND_PROCESSING_PROFILE` | `production` when unset | Explicitly set `testing` | Explicitly set `optimized` |
| `BACKGROUND_PROCESSING_ENABLED` | true | false | true |
| `NEWSLETTER_SCHEDULER_ENABLED` | true | false | true |
| `AUTO_CACHE_REFRESH_ENABLED` | true | false | true |
| `AUTOMATIC_ENRICHMENT_ENABLED` | true | false | true |
| `FRONTEND_POLLING_ENABLED` | true | false | true |

`production` preserves existing unattended behavior and successful-refresh
cadences. `optimized` is an explicit opt-in to the proposed slower maintenance
cadences; it does not otherwise rewrite reporting refresh policies. `testing`
disables unattended processing by default; it does not change data sources or
turn paid manual actions into mocks.

### Configuration precedence

1. Exported process environment takes precedence over existing dotenv fallback
   loading (`load_dotenv` does not override exported values).
2. Explicit profile selects defaults; absent profile means `production`.
3. Explicit individual boolean overrides its profile default.
4. Effective child = global enabled **AND** requested child. A child `true`
   cannot bypass global `false`. Invalid children fail even under a global veto.
5. Explicit maintenance intervals override profile schedule defaults. Worker,
   service environment loaders, and Home health freshness use the shared cadence
   resolver and common worker safety bounds.
6. Intentional authenticated user actions and explicit bounded operator commands
   are manual work, not individual unattended switches. They retain their
   existing authorization, selection scope, validation and service safeguards.

Enabling a child under `testing` therefore requires explicitly enabling both
the global switch and that child. Enabling the global switch alone leaves all
child switches false; it does permit the maintenance supervisor, whose control
is the global switch itself.

For local dotenv fallback, existing entry points differ: web startup loads
`backend/.env` first; the maintenance worker loads repository `.env` before
`backend/.env`. Some imported services also load these files. Put deployment
policy in exported Render process settings, consistently across web, worker and
cron services; do not rely on conflicting dotenv files. No dotenv file was edited.

### Frontend build settings

Optional build-time restrictions use CRA's public environment convention:

| Setting | Default |
| --- | --- |
| `REACT_APP_BACKGROUND_PROCESSING_PROFILE` | `production`; supports the same three names |
| `REACT_APP_BACKGROUND_PROCESSING_ENABLED` | true except in testing |
| `REACT_APP_FRONTEND_POLLING_ENABLED` | true except in testing |

The browser polls only if both backend effective policy and build-time policy
permit it. Build-time `true` never overrides backend `false`; a local global
`false` vetoes its polling child. These public values contain no secrets.

## Maintenance settings

| Variable | Production/testing schedule default | Optimized default | Environment bounds |
| --- | --- | --- | --- |
| `MAINTENANCE_REFRESH_INTERVAL_SECONDS` | 60 | 60 | 60–300 |
| `MAINTENANCE_DISCOVERY_SECONDS` | 120 | 900 | 60–3,600 |
| `MAINTENANCE_TODAY_SECONDS` | 180 | 3,600 | 120–3,600 |
| `MAINTENANCE_TOTAL_SECONDS` | 3,600 | 86,400 | 1,800–86,400 |
| `MAINTENANCE_RECONCILE_SECONDS` | 21,600 | 86,400 | 3,600–604,800 |
| `MAINTENANCE_DATA_HEALTH_SECONDS` | 1,800 | 86,400 | 900–86,400 |

Testing's schedule values are relevant only to intentional manual execution or
an explicit global opt-in. The disabled worker exits successfully before
initialization, lock acquisition, due-plan reads, or provider calls. A continuously
supervised Render worker may restart an exited process: after approval, suspend
or remove its unattended deployment while testing rather than leave it restarting.
No hosting changes have been made by this implementation.

Existing safety controls remain supported:

| Variable | Default | Bounds / role |
| --- | --- | --- |
| `MAINTENANCE_BOOTSTRAP_DAYS` | 14 | 1–30 |
| `MAINTENANCE_RETENTION_DAYS` | 30 | 1–90; at least bootstrap window |
| `MAINTENANCE_MAX_OBSERVATIONS` | 50,000 | 1–500,000 |
| `MAINTENANCE_PAGE_SIZE` | 500 | 1–5,000 |
| `MAINTENANCE_MAX_DISCOVERY_PAGES` | 10 | 1–100 |
| `MAINTENANCE_OVERLAP_SECONDS` | 300 | 1–86,400 |
| `MAINTENANCE_MAX_COUNT_REQUESTS` | 64 | 1–256 |
| `MAINTENANCE_PENDING_GRACE_SECONDS` | 300 | 1–86,400; reporting classification |
| `MAINTENANCE_PROCESSING_GRACE_SECONDS` | 900 | Existing processing classification |

Explicit in-process synthetic fixture configurations can retain smaller service
cadences; environment-loaded application/worker schedules share the documented
bounds. Data Health retains its fixed 256-request budget, four query slots per
client and 120-second collection timeout. Completed-day reconciliation still
covers the preceding two days. Worker sleep follows a cycle; run time and the
base interval can delay effective scheduling. Reporting remains Eastern time
with existing DST-aware day boundaries.

Existing report freshness variables are unchanged:

| Variable | Default |
| --- | --- |
| `DATA_QUALITY_SYNC_STALE_SECONDS` | 3,600 |
| `MARKETING_METRICS_SYNC_STALE_SECONDS` | 1,800 |
| `SERVICE_LINE_METRICS_SYNC_STALE_SECONDS` | 21,600 |
| `SEARCH_CONSOLE_CACHE_TTL_SECONDS` | 21,600 |
| `EMPLOYEE_PRODUCTIVITY_SYNC_STALE_SECONDS` | 1,800 |
| `HARVEST_HISTORY_START_DATE` | `2022-01-01` |
| `QUICKBOOKS_FINANCIALS_START_YEAR` | 2021 |

Existing provider/account/auth variables are still required for the corresponding
manual or automatic operation: `DATABASE_URL`, Dynamics OAuth/API configuration,
`SEAMLESS_API_KEY`, `POWER_AUTOMATE_API_KEY`, Harvest configuration, Google
credentials/property/site configuration, QuickBooks configuration, and existing
application authentication settings. This phase adds no credentials and changes
none of their values. Other unrelated settings remain documented in README.

## Recommended Render testing configuration

Set consistently on every relevant service **only after approval**:

```dotenv
BACKGROUND_PROCESSING_PROFILE=testing
BACKGROUND_PROCESSING_ENABLED=false
NEWSLETTER_SCHEDULER_ENABLED=false
AUTO_CACHE_REFRESH_ENABLED=false
AUTOMATIC_ENRICHMENT_ENABLED=false
FRONTEND_POLLING_ENABLED=false
```

Only the profile is required to select those defaults. Listing each switch makes
operational intent explicit. Keep legitimate credentials and valid intervals.
Review existing shared environment groups for overrides. The running web API
remains available for authenticated manual actions. No external flow is changed.

## Recommended Render production configuration

Deploy first with the default `production` profile to preserve current behavior.
After reviewing desired freshness and catch-up state, opt in consistently:

```dotenv
BACKGROUND_PROCESSING_PROFILE=optimized
BACKGROUND_PROCESSING_ENABLED=true
NEWSLETTER_SCHEDULER_ENABLED=true
AUTO_CACHE_REFRESH_ENABLED=true
AUTOMATIC_ENRICHMENT_ENABLED=true
FRONTEND_POLLING_ENABLED=true
MAINTENANCE_REFRESH_INTERVAL_SECONDS=300
MAINTENANCE_DISCOVERY_SECONDS=900
MAINTENANCE_TODAY_SECONDS=3600
MAINTENANCE_TOTAL_SECONDS=86400
MAINTENANCE_RECONCILE_SECONDS=86400
MAINTENANCE_DATA_HEALTH_SECONDS=86400
```

The automatic-enrichment opt-in requires business approval and review of existing
Power Automate consumers. Keep it false if unattended paid enrichment is unwanted.
Keep one intended maintenance scheduler owner. This phase retains the existing
maintenance advisory locks but does not solve every duplicate-work exposure.

## Manual actions and saved data

- Account search and selected manual enrichment retain their authenticated routes,
  field selection, validation and limits. Disabling automatic enrichment does not
  disable manual selected enrichment, AI chat, or intentional CRUD actions.
- `refresh=true` on existing report endpoints is an intentional action. It can
  refresh marketing/SEO/service-line/productivity caches even when automatic
  refresh is disabled. Existing active-sync guards and Harvest's atomic lease
  still apply. When automatic refresh or backend polling is disabled, manual
  cache refresh completes in the HTTP request, so the response shows the result
  without periodic progress polling. Other production behavior remains unchanged.
- Explicit account-cache and website-metrics refresh bypass their recent in-process
  source cache; ordinary automatic refresh retains its existing cache behavior.
- Explicit refresh parameters/buttons are supplied for memory-only project,
  financial, outlook, RFP, backlog, conversion and billable reports. Cold
  navigation does not initiate their expensive historical loads when automatic
  refresh is disabled. Saved memory reports remain readable even after TTL;
  absence returns HTTP 409 with instructions to select Refresh. Memory-only
  reports are unavailable after restart until manually loaded; no new durable
  historical cache has been introduced. Billable saved results are capped at 64
  report keys. PostgreSQL-backed caches continue to survive restarts.
- Ordinary stale/empty legacy account-cache reads do not schedule rebuilds in
  testing. `/metrics` does not launch its legacy cache-refresh task. Explicit
  data-quality refresh retains existing scope/limits and active-sync protection.
- Home serves persisted counts/health/observations with existing unknown/stale
  semantics. Missing-total fallback does not contact Dynamics when automatic
  refresh is off. Home's existing Refresh rereads saved snapshots; it does not
  become an unbounded provider refresh.
- Newsletter reads serve saved observations. Automatic weekly catch-up requires
  both newsletter and automatic-cache switches. Explicit newsletter Refresh
  checks whether the existing weekly observation is due; it does not overwrite
  an already captured week or capture ahead of its weekly boundary. No next
  scheduled capture is advertised when the scheduler is disabled.
- Polling, syncing progress timers and automatic Home focus refresh are disabled
  by effective frontend policy. A visible banner explains stale/unavailable saved
  data. Missing-report errors provide a manual-refresh action. Direct paginated
  lookups/list browsing remain intentional reads; policy is not a blanket ban on
  all external requests made while using the application.

Intentional bounded maintenance from repository root:

```bash
python -m backend.app.workers.maintenance_refresh --once --manual
```

With Render root `backend`, use `python -m app.workers.maintenance_refresh --once --manual`.
`--manual` requires `--once`; it cannot enable a continuous worker. This processes
one bounded **due** cycle, respecting locks/checkpoints/budgets; it neither forces
all snapshots nor drains an unlimited backlog. Newsletter operator catch-up is
`python -m backend.app.services.newsletter --manual` (adjust module prefix for
backend root). Never install these explicit manual bypasses as recurring jobs in
a testing deployment. Existing `--once` without `--manual` obeys global policy.

## Power Automate compatibility

`POST /accounts/enrich-one/{id}` still authenticates before policy is evaluated.
When automatic enrichment is disabled it returns HTTP 200 with:

```json
{"account_id":"requested-id","account_name":null,"status":"disabled","reason_code":"automatic_enrichment_disabled","skipped_reason":"Automatic enrichment is disabled.","fields_updated":[],"retryable":false}
```

No Account read, Seamless dispatch, Dynamics PATCH, history row, or cache
invalidation occurs for that disabled delivery. The service entry point has a
second policy guard before provider work. Credentials are not removed or relaxed.
HTTP 200 avoids normal HTTP-error retries; it is **not** a claim that enrichment
succeeded. Existing flow response schemas, success branches, custom retry loops,
Do Until conditions, Account-update triggers and any external monitoring must be
reviewed to treat `disabled` as terminal/non-retryable, not as `updated` or `failed`.
A flow that retries based on body contents can still retry a 200 response.

Flow definitions/deployment are not available locally, so compatibility cannot be
certified from backend source. Export/redact and review them before production
cutover. Do not replay a backlog of disabled deliveries automatically; resume or
reprocess selected Accounts intentionally after reviewing credits and state.
No live flow was inspected through its API or modified.

## Expected workload changes

For successful one-page discovery, unsplit aggregates, steady state and no manual
or external traffic, approximate refresh opportunities per day are:

| Operation | Existing defaults | Optimized |
| --- | --- | --- |
| Discovery | 720 | 96 |
| Today's count | 480 | 24 |
| Recent completed-day recounts | 8 | 2 |
| Total count | 24 | 1 |
| Data Health | 48 | 1 |

This implies roughly 89% fewer sync-state updates and 90% fewer Dynamics
maintenance query requests in that simple scenario. A 300-second supervisor wait
also reduces idle cycle opportunities by about 80%. Bootstrap, pagination,
aggregate splitting, retries, midnight finalization, runtime and actual cadence
alignment affect results. Testing global-off removes these unattended refreshes
entirely; authenticated reads/manual work and infrastructure baseline costs remain.

No dollar savings are claimed. Provisioned Render bills do not automatically
shrink with fewer writes. Measure activity deltas, provider usage, CPU/RSS and
latency before approving any service/tier changes in a later phase.

## Historical initial deployment and rollback — superseded below

1. Review the diff, automated checks and external flow contract. Inventory current
   service commands/replicas, release IDs and redacted settings. Record the current
   effective settings for rollback without copying secrets into this document.
2. Deploy the backend to an approved nonproduction environment with valid
   authentication schema and testing policy; no database migration is required
   by this phase. Confirm `/processing-config` requires authentication.
3. Deploy the matching frontend after backend policy endpoint availability. Verify
   saved-data banners, missing-report instructions and explicit Refresh. Backend
   flags govern polling; build-time restrictions can make it more restrictive.
4. Verify disabled worker startup exits before database/API work. After separate
   approval, suspend unattended worker/cron ownership in testing to prevent
   supervisor restart loops. Do not deploy that operational change implicitly.
5. Review saved pending discovery interval, cursor, retention coverage and latest
   successful snapshots. A pause beyond retention may require a separately
   reviewed recovery; never reset a cursor/watermark to hide missing coverage.
6. Review Power Automate response handling. Promote to production only with
   approval. Initially use legacy `production`; opt into optimized schedules in a
   separate reviewed configuration change. Inspect existing metrics/logs for
   freshness, errors, workload and unexpected retries without launching paid probes.

Rollback: restore previously recorded profile/switch/interval overrides and
restart relevant services. Setting `production` alone does not override explicit
intervals or false switches. Remove/restore optimized overrides as appropriate.
For a code rollback, roll back frontend first (or alongside backend); otherwise
new frontend against an old backend pauses polling when policy retrieval fails.
No new schema/data migration needs reversal. Do not delete caches, history or
pending maintenance state. Re-enable scheduler ownership deliberately and review
catch-up work/credits before allowing external automatic enrichment again.

## Validation and remaining limitations

Tests use synthetic fixtures and mocked providers; database-backed regressions
ran against a dedicated UTF-8 PostgreSQL 14 cluster under `/tmp` on loopback port
55439. Both `DATABASE_URL` and `TEST_DATABASE_URL` were explicitly set to that
cluster. A test-process socket guard rejected external network connections and
was inherited by Python subprocesses. No production URL/credentials were printed.
The initial disposable SQL_ASCII cluster caused fixture verification failures;
recreating only that disposable cluster as UTF-8 resolved them without code or
production schema changes.

For future local runs, provision a disposable loopback PostgreSQL database and
set **both** database variables to it before collecting tests (some existing
fixtures retain a `DATABASE_URL` fallback):

```bash
DATABASE_URL="$TEST_DATABASE_URL" venv/bin/python -m pytest backend -q
cd frontend
CI=true npm test -- --watchAll=false --runInBand
CI=true npm run build
```

Never point these test commands at Render or another persistent database. Provider
fixtures must remain mocked. Detailed final check counts are recorded below.

Remaining risks: manual historical refreshes retain existing request volumes and
may exceed browser/proxy timeouts; failed browser requests do not guarantee the
server stopped work. Existing non-atomic refresh status guards are preserved, not
upgraded to cross-process leases in this phase. Paid-operation idempotency,
credit reservations, incremental durable reporting, connection pooling,
checkpoint-write consolidation, permanent-error backoff, runtime DDL and global
cache eviction remain later work. Duplicate web newsletter schedulers remain
possible while enabled. In-process caches can differ between replicas and vanish
on restart. Existing valid production defaults intentionally retain current
costs until the new settings are explicitly selected.


## Implementation-only check results before release review

| Check | Result |
| --- | --- |
| Full backend regression suite | **555 passed**, including 334 subtests; 2 existing Google SDK Python 3.10 support warnings |
| Full frontend regression suite | **129 passed** across 21 suites; 1 existing opt-in table-performance measurement skipped |
| Frontend production build | **Passed**; existing Browserslist database-age notice |
| Python compilation | **Passed** |
| `git diff --check` | **Passed** |

The additional policy tests cover production/testing defaults, global vetoes,
validation, optimized intervals, disabled startup/worker/provider work,
request-triggered refresh suppression, saved/missing/stale responses, authenticated
manual actions, active-sync guards, deliberate memory-cache bypass, backend-driven
frontend polling, failed policy retrieval, and retained report data after a failed
manual refresh. PostgreSQL regression tests verify pending-checkpoint preservation
across a testing pause and immediate resume under optimized cadences. Existing
pagination, advisory-lock, cancellation, midnight and recovery tests also pass.

## Complete modified-file inventory

At the implementation-only checkpoint there were 41 changed/new files, left uncommitted for review. The release-review delta is listed at the end of this document. No tracked file was
removed. The following inventory includes every implementation, test and documentation
file changed in this phase:

- New: [backend/app/background_processing.py](../backend/app/background_processing.py)
- Modified: [backend/app/main.py](../backend/app/main.py)
- Modified: [backend/app/routes/accounts.py](../backend/app/routes/accounts.py)
- Modified: [backend/app/routes/company_financials.py](../backend/app/routes/company_financials.py)
- Modified: [backend/app/routes/economic_indicators.py](../backend/app/routes/economic_indicators.py)
- Modified: [backend/app/routes/employee_productivity.py](../backend/app/routes/employee_productivity.py)
- Modified: [backend/app/routes/maintenance.py](../backend/app/routes/maintenance.py)
- Modified: [backend/app/routes/marketing.py](../backend/app/routes/marketing.py)
- Modified: [backend/app/services/cache.py](../backend/app/services/cache.py)
- Modified: [backend/app/services/dynamics.py](../backend/app/services/dynamics.py)
- Modified: [backend/app/services/economic_indicators.py](../backend/app/services/economic_indicators.py)
- Modified: [backend/app/services/harvest.py](../backend/app/services/harvest.py)
- Modified: [backend/app/services/maintenance_data_health.py](../backend/app/services/maintenance_data_health.py)
- Modified: [backend/app/services/maintenance_home.py](../backend/app/services/maintenance_home.py)
- Modified: [backend/app/services/maintenance_observations.py](../backend/app/services/maintenance_observations.py)
- Modified: [backend/app/services/maintenance_total.py](../backend/app/services/maintenance_total.py)
- Modified: [backend/app/services/newsletter.py](../backend/app/services/newsletter.py)
- Modified: [backend/app/services/quickbooks.py](../backend/app/services/quickbooks.py)
- New: [backend/app/test_background_processing.py](../backend/app/test_background_processing.py)
- Modified: [backend/app/workers/maintenance_refresh.py](../backend/app/workers/maintenance_refresh.py)
- Modified: [backend/app/workers/test_maintenance_refresh.py](../backend/app/workers/test_maintenance_refresh.py)
- New: [docs/background-processing-optimization.md](../docs/background-processing-optimization.md)
- Modified: [frontend/src/App.js](../frontend/src/App.js)
- New: [frontend/src/backgroundProcessing.js](../frontend/src/backgroundProcessing.js)
- New: [frontend/src/backgroundProcessing.test.js](../frontend/src/backgroundProcessing.test.js)
- Modified: [frontend/src/components/AccountsBySector.js](../frontend/src/components/AccountsBySector.js)
- Modified: [frontend/src/components/BillableBreakdownCard.js](../frontend/src/components/BillableBreakdownCard.js)
- Modified: [frontend/src/components/ContractBacklogSelected.js](../frontend/src/components/ContractBacklogSelected.js)
- Modified: [frontend/src/components/EconomicIndicators.js](../frontend/src/components/EconomicIndicators.js)
- Modified: [frontend/src/components/EmployeeProductivity.js](../frontend/src/components/EmployeeProductivity.js)
- Modified: [frontend/src/components/MaintenanceHome.js](../frontend/src/components/MaintenanceHome.js)
- Modified: [frontend/src/components/MarketingListConversionAnalysis.js](../frontend/src/components/MarketingListConversionAnalysis.js)
- Modified: [frontend/src/components/MarketingMetrics.js](../frontend/src/components/MarketingMetrics.js)
- Modified: [frontend/src/components/MarketingSource.js](../frontend/src/components/MarketingSource.js)
- Modified: [frontend/src/components/MetricsDashboard.js](../frontend/src/components/MetricsDashboard.js)
- Modified: [frontend/src/components/NewsletterSubscribers.js](../frontend/src/components/NewsletterSubscribers.js)
- Modified: [frontend/src/components/ProductivityProjects.js](../frontend/src/components/ProductivityProjects.js)
- Modified: [frontend/src/components/RfpOverallSuccessRate.js](../frontend/src/components/RfpOverallSuccessRate.js)
- Modified: [frontend/src/components/SalesOutlook.js](../frontend/src/components/SalesOutlook.js)
- Modified: [frontend/src/components/SalesOutlookRfp.js](../frontend/src/components/SalesOutlookRfp.js)
- Modified: [frontend/src/components/ServiceLineFinancials.js](../frontend/src/components/ServiceLineFinancials.js)

# Phase 1 release-readiness review

## Historical review determination: NO-GO before blocker remediation

The optimized schedule is functional and can substantially reduce healthy idle
maintenance work. The requested release criteria are not yet all met: some manual
reports have no total execution deadline, testing-mode synchronous refresh can
outlive browser timeouts, and several persisted report refreshes have no atomic
cross-process owner. Passing regression tests do not establish those properties.
Production deployment, optimized-profile activation and live service changes
remain unapproved and were not executed.

This assessment reviews the full uncommitted feature implementation on
`feature/background-processing-optimization`, based on `2a5343b8`. All 41 existing
changed/new files were preserved before review in `/tmp/c360-release-review-before`
with a patch and SHA-256 manifest. Changes below are incremental Phase 1 fixes;
no commits, pushes, merges, production-data access or deployment occurred. Public
Render/Vercel documentation was consulted; application providers were mocked.

## Issue classification and evidence

Paths/line numbers below refer to the reviewed source, not an assumed deployed
release. GitHub line anchors are provided for source navigation.

| ID / classification | Finding, impact and disposition | Evidence |
| --- | --- | --- |
| **RB1 — open release blocker** | Manual execution is not consistently bounded end to end. Harvest's five-minute collection budget exceeds the employee UI's 30-second HTTP timeout when the new synchronous manual path is used. QuickBooks bounds individual calls but traverses all months, accepts arbitrarily long numeric `Retry-After`, and has no overall report deadline. SEO/GA4 use blocking SDK operations without explicit overall refresh deadlines. Some manual frontend requests have no Axios timeout. A disconnected/timed-out browser does not prove provider work stopped. **Not fixed by imposing arbitrary limits that could silently truncate business reports.** | [manual marketing paths](../backend/app/routes/marketing.py#L53), [Harvest timeout/lease](../backend/app/services/harvest.py#L28), [employee browser deadline](../frontend/src/components/EmployeeProductivity.js#L168), [QuickBooks retries/history](../backend/app/services/quickbooks.py#L705), [Search Console execute](../backend/app/services/search_console.py#L45), [GA4 report](../backend/app/services/service_line_metrics.py#L76). |
| **RB2 — open release blocker** | Read-status-then-schedule is not mutual exclusion. Website, SEO, service-line and legacy account-cache refreshes can start twice across processes or racing requests. Memory-only reports and QuickBooks also lack shared refresh ownership. Force refresh now coalesces within the existing generic cache lock, but that does not coordinate replicas or direct report services. A real disposable-PostgreSQL/mock-provider test demonstrates two concurrent service-line loaders entering the same report. Resolving the full gap needs a reviewed ownership/timeout contract; no Phase 2 queue/lease architecture was introduced. | [service-line writer](../backend/app/services/service_line_metrics.py#L338), [website writer](../backend/app/services/dynamics.py#L2689), [SEO writer](../backend/app/services/search_console.py#L168), [legacy cache writer](../backend/app/services/dynamics.py#L430), [generic cache](../backend/app/services/cache.py#L13), [characterization tests](../backend/app/test_background_release_readiness.py). |
| **RB3 — fixed in review** | Survey navigation and qualified-lead report navigation bypassed testing-mode saved-report policy and could scan all historical Dynamics pages. They now serve exact saved reports, return clear 409/manual-refresh instructions when absent, and require explicit `refresh=true` to load when automatic refresh is off. Successful production/optimized navigation behavior remains live as before. Saved reports are memory-only, bounded to 64 qualified-report keys and one survey report. | [qualified report](../backend/app/services/dynamics.py#L3382), [qualified route](../backend/app/routes/accounts.py#L276), [surveys](../backend/app/services/surveys.py#L57), [survey route](../backend/app/routes/surveys.py#L10). |
| **RB4 — fixed in review** | Website refresh could substitute zeros for provider failures, store them as a successful fresh report and overwrite saved observations. A partial provider failure now fails the refresh, leaves memory/persisted payloads and successful timestamps intact, and records an error. Genuine successful zero results still remain valid data. | [website collection](../backend/app/services/dynamics.py#L2531), [failure regression](../backend/app/test_background_release_readiness.py). |
| **RB5 — fixed in review** | The newly available manual survey action inherited a missing module-prefix authorization rule. `/surveys` is now protected by the Management module rule, matching its sole dashboard placement. Anonymous and prospecting-only survey refreshes are rejected before provider work. Review any external authenticated survey consumers before rollout. | [module rules](../backend/app/main.py#L62), [management placement](../frontend/src/managementDashboard.js#L587), [authorization regression](../backend/app/test_background_release_readiness.py). |
| **C1 — fixed in review** | Explicitly empty frontend profile silently selected production through `||`, while the backend rejected empty profiles. Frontend now uses nullish defaulting and rejects the empty string. | [frontend policy](../frontend/src/backgroundProcessing.js#L6), [validation tests](../frontend/src/backgroundProcessing.test.js). |
| **C2 — fixed in review** | Simultaneous forced loads through `AsyncStaleCache` serialized but redundantly reloaded after the first completed. Requests waiting on the same lock now reuse a result stored after their arrival; a later separate intentional refresh still reloads. | [cache get](../backend/app/services/cache.py#L13), [concurrent refresh regression](../backend/app/test_background_release_readiness.py). |
| **C3 — fixed in review** | Prospecting navigation focus/hover still performed speculative prefetch when automatic processing was disabled. Prefetch now honors effective polling/cache policy; explicit tab navigation remains available. | [prefetch policy](../frontend/src/prospectingDashboard.js#L75), [navigation regressions](../frontend/src/prospectingDashboard.test.js). |
| **OG1 — outstanding operational gate** | Actual Render replicas/commands/overrides, deployed commit, PostgreSQL version/pool endpoint, Vercel environment scopes and Power Automate exports are unavailable in the repository. Resource/freshness estimates cannot certify those deployed settings. No live configuration was inspected or changed. | Repository has no Render blueprint or exported enrichment flow; [README flow contract](../README.md#L307), [Vercel rewrite](../frontend/vercel.json). |
| **OG2 — outstanding business acceptance** | Discovery can lag 15 minutes plus scheduling/run time; total and health snapshots can be a day old, with existing health stale detection at twice its cadence. The total-count read model also advertises up to 24 hours of source age at fetch, so daily caching can imply about 48 hours of age under that metadata assumption, plus delay. No backend business operation is removed by optimized mode, but business owners must accept the new Home freshness. | [cadences](../backend/app/background_processing.py#L24), [health freshness](../backend/app/services/maintenance_data_health.py#L143). |

RB1/RB2 contain pre-existing shortcomings as well as exposure through new manual
paths. They are blockers against the explicitly requested release criteria, not
claims that every issue was introduced by Phase 1. The remaining timeout/ownership
redesign was not quietly recast as completed Phase 1 work. The two
`KnownReleaseGapCharacterizationTest` cases deliberately pass when they reproduce
unsafe behavior; they are evidence of the NO-GO, not safety acceptance tests.

To close RB1, define total provider/request budgets and a UI completion/error
contract, including cancellation/late completion of Google SDK threads and proxy
limits. To close RB2, define report identity and atomic ownership across actual
processes, coordinate it with timeouts/recovery, and prove one provider dispatch
under simultaneous requests. Reuse existing patterns if appropriate, but approve
that focused follow-up before adding any durable queue or broad Phase 2 work.

## Configuration verification

Verified policy names and values:

| Variable | Unset default / accepted values | Production | Optimized | Testing |
| --- | --- | --- | --- | --- |
| `BACKGROUND_PROCESSING_PROFILE` | `production`; `production`, `optimized`, `testing` | production | optimized | testing |
| `BACKGROUND_PROCESSING_ENABLED` | Profile default; true/false | true | true | false |
| `NEWSLETTER_SCHEDULER_ENABLED` | Profile default; true/false | true | true | false |
| `AUTO_CACHE_REFRESH_ENABLED` | Profile default; true/false | true | true | false |
| `AUTOMATIC_ENRICHMENT_ENABLED` | Profile default; true/false | true | true | false |
| `FRONTEND_POLLING_ENABLED` | Profile default; true/false | true | true | false |

Names are case-sensitive; values are trimmed and case-insensitive. Explicit empty
strings are invalid. Boolean `yes/no`, `on/off`, and `1/0` are invalid. All boolean
children are validated even if global is false. Interval variables accept integers
in the bounds in the implementation tables above, not booleans or disable tokens.

Exported process variables win over dotenv fallback. Explicit child settings win
over profile defaults but global false vetoes all children. Explicit interval
settings win over schedule defaults. Existing conflicting dotenv-file precedence
between entry points is documented above; exported settings avoid that ambiguity.
The web lifespan validates all policy flags; maintenance entry points validate
cadences, and service loaders/Home use the same interval resolver when read.
A settings change requires deployment/restart of each relevant process; the web
newsletter task is created at lifespan entry and browser policy is read on mount.

Browser build names are exactly `REACT_APP_BACKGROUND_PROCESSING_PROFILE`,
`REACT_APP_BACKGROUND_PROCESSING_ENABLED`, and `REACT_APP_FRONTEND_POLLING_ENABLED`.
They have the same profile/boolean defaults and parsing. Effective browser polling
requires backend effective global/polling **and** build effective global/polling.
Backend defaults can therefore safely veto an older production-configured browser
build. A frontend testing build alone cannot stop backend workers or flows.

Changing a child true cannot bypass global false. Explicit user refreshes,
selected manual enrichment and `--once --manual` are documented intentional
exceptions to unattended policy. Trusted low-level refresh functions remain
callable by operator code; this policy is not a process-wide network firewall.
No public unauthenticated manual bypass was found.

## Functionality and policy-path review

| Area | Optimized behavior | Testing behavior / remaining qualifications |
| --- | --- | --- |
| Sophie Maintenance | Existing authorization, read model, recent/attention views, pagination, snapshots, cursor/watermark recovery and locks preserved; slower successful refresh cadence. | Saved Home data and unknown/stale warnings remain. No missing-total Dynamics fallback, metrics-triggered mirror rebuild or Home focus/coverage polling. Intentional bounded operator cycle remains available. |
| Management | Existing reports, date filters and explicit refresh remain. | Memory reports serve saved data or 409 instructions. Survey historical scan is now gated. Timeout/ownership blockers above remain for manual loads. |
| ProspectEngage Clients | Existing bounded live Account list, creation and user operations remain. | Intentional live client/account lookup/CRUD still works. Conversion/qualified historical reports use saved-data policy. Speculative prefetch is suppressed. Qualified-lead UI is currently retired from the active shell but its API and component remain protected/callable. |
| Marketing | Existing provider/report functions and explicit refresh remain; provider-failure zero replacement corrected. | Saved website/SEO/service-line payloads remain; stale/empty GETs do not schedule loads. Explicit refresh remains, subject to RB1/RB2. |
| Company Financials | Existing organization-keyed report, token refresh and sample/configuration behavior remain; no new periodic job. | Saved organization report or 409, then explicit refresh. No durable historical cache was added. Existing missing-configuration sample fallback is still labeled Sample, not verified production financials. |
| Employee Productivity | Existing report selection, Harvest lease/300-second collection budget and cached payload preserved. | Saved rows on navigation. Intentional refresh remains; five-minute server work versus 30-second browser timeout is a blocker. Billable report saved-memory cache remains capped at 64 keys. |
| Software Inventory | Existing bounded list, schema/lookup discovery, ETag-aware edits, creation/deletion and authentication remain. | Opening/using this live editor still performs bounded intentional Dynamics metadata/list lookups. No automatic sync timer exists here. Testing mode is not offline/read-only mode and does not suppress intentional CRUD. |
| Automatic account enrichment | Same enabled route/provider/account decisions and attempted metadata; new schedule does not invoke enrichment. | Disabled response is returned before Account/provider/history processing. Selected manual enrichment is separate and remains enabled for authorized users. |
| Newsletter tracking | Weekly Monday 9 a.m. Eastern observation, saved monthly display, timezone behavior and explicit due catch-up remain. | Scheduler and read-side catch-up disabled by defaults. Manual Refresh checks only due weekly capture, never overwrites an existing week. |

Other intentional live account searches, list/member browsing, software lookups,
OpenAI chat and CRUD are not background schedulers. Their existence is a declared
exception, not proof that testing mode blocks all outgoing traffic. Existing
runtime database initialization and authentication reads also remain. No
additional ungated unattended scheduler was found after the fixes above.

## Power Automate compatibility and Account recovery

The repository README explicitly describes an intended **row added** flow and
states that no automatic Account enrichment flow is included. There is no exported
flow, JSON Parse schema, retry policy or response-condition definition to audit.
The supplied production statistics are compatible with calls having happened, but do not identify who called them
or how those callers handle a new status.

The disabled response is HTTP 200:

```json
{"account_id":"requested-id","account_name":null,"status":"disabled","reason_code":"automatic_enrichment_disabled","skipped_reason":"Automatic enrichment is disabled.","fields_updated":[],"retryable":false}
```

- Review also restored the normal `account_name`/`skipped_reason` response keys on
  disabled deliveries (`account_name` remains null because no Account read occurs).
  This reduces missing-key surprises but cannot validate unknown enum/required/type
  constraints or downstream business branches.
- An HTTP action that uses HTTP success/failure alone sees this as transport
  success. That is not enrichment success. A strict Parse JSON enum or downstream
  condition expecting only old statuses can still fail; a custom Do Until/retry
  branch can retry despite 200 and `retryable:false`. The backend cannot control
  those branches. **Actual flow interpretation and retry safety are unverified.**
- Valid machine authentication compares the configured key and takes the guarded
  route: no Dynamics GET/PATCH, Seamless dispatch, enrichment-history row, cache
  invalidation or business-database connection. A bearer-user call still performs
  existing authentication/authorization lookups. Middleware/login activity is not
  accurately described as zero database work for all callers.
- Disabled calls never set `cr73c_enrichmentattempted` or its timestamp. Accounts
  are not incorrectly marked processed by backend code. An external flow could
  mark them based on HTTP 200; its definitions must be reviewed before disabling
  automatic enrichment on that flow's target environment.
- Reenabling the flag does **not** replay skipped requests. The discovery worker
  observes Accounts and counts them; it does not call Seamless. Disabled deliveries
  are intentionally not inserted into the enrichment ledger, and a creation-only
  flow has no reason to retrigger for old Accounts. There is no durable disabled
  queue, recovery promise or automatic rescan hidden in this feature.
- Recover from approved external run history/Account selection: identify Accounts
  whose attempts were disabled, verify the current attempted flag and business
  eligibility, review credits, and intentionally replay a bounded selected set or
  use authenticated selected manual enrichment. Do not clear true attempted flags
  or trigger a full-population replay. Manual selected enrichment does not have the
  same automatic attempted-metadata policy; choose the desired semantics first.
- Recommended production optimized settings leave automatic enrichment true,
  preserving this flow contract. Disabling it is a separate operational decision
  requiring flow-owner sign-off on `disabled` and any downstream writes.

No flow was called or modified during this review. The proposed response is
reasonable for reducing ordinary HTTP-error retries, but cannot be certified
compatible with unknown flows.

## Manual refresh acceptance matrix

| Property | Verified outcome |
| --- | --- |
| Authentication/authorization | Existing module/user restrictions preserved; survey Management restriction added and tested; machine enrichment key remains endpoint-specific. Invalid page sizes/field selections still reject before provider work. |
| Total wall-clock bound | **Not established consistently — RB1.** Per-request HTTPX limits are not whole pagination/report limits. Google thread cancellation is not established. |
| Coalescing / ownership | Generic memory cache coalesces simultaneous force calls within one process after fix. Maintenance tasks have shared advisory locks; Harvest has a persisted lease. **Other shared refreshes lack durable ownership — RB2.** |
| Failure/data retention | Saved SQL/cache payloads remain on ordinary failed refreshes; website partial-failure zero replacement fixed. Added survey/qualified saved policies retain last successful data. Some existing UI components still show a top-level error in place of a chart, though backend saved data survives. |
| Progress/freshness | Existing `sync.status`, last-success timestamps, stale/unknown Home values and testing banner remain. Five-second polls stop under effective disabled polling. A manual action can return an already-running state rather than starting duplicate work, but users with polling off may need to reread it explicitly. Timeout ambiguity prevents claiming universal accurate completion feedback. |
| Failed request replay | No automatic retry of paid manual enrichment was added. Browser timeout must not be treated as proof of no provider dispatch or no Dynamics write. |

The selected-manual-enrichment request has a minimum of one Account but no
maximum batch size (`routes/accounts.py:61`); its one-second pacing
(`services/dynamics.py:4605`) is not a total execution bound. This is part of RB1,
not a claim that all manual work is safely limited. Truncating or abandoning a paid
batch without a recovery contract would be an inappropriate audit fix.

The fix tests do not exercise real provider latency, deployed proxy deadlines,
actual Dataverse privileges, production data size or multiple Render replicas.
Those limits are explicit rather than inferred from passing mocks.

## Daily and monthly workload model

These are **nominal scheduling estimates**, not measured production rates or hard
limits. A month means 30 ordinary 86,400-second days, one maintenance owner,
healthy steady state after bootstrap, negligible execution time, one discovery
page per run, one aggregate query per counted date, and nonempty unsplit health
aggregation (first-created boundary + one aggregate = two requests). No incoming
users/flows, forced work, restarts, outages, backlog, DST boundary or midnight
finalization corrections are included in the primary table.

Two optimized columns matter: selecting `optimized` alone keeps the supervisor
wait at **60 seconds**. The recommended explicit 300-second wait is required for
the additional reduction in idle database cycles. Cadence and run time round
refreshes to later cycles, so actual completed counts are generally lower/delayed.

| Operation | Production default / day | Optimized default / day | Optimized + 300s wait / day | Testing default / day |
| --- | ---: | ---: | ---: | ---: |
| Supervisor cycle opportunities | 1,440 | 1,440 | 288 | 0 |
| Discovery refreshes | 720 | 96 | 96 | 0 |
| Today's count refreshes | 480 | 24 | 24 | 0 |
| Prior-two-day recounts | 8 | 2 | 2 | 0 |
| Total snapshot refreshes | 24 | 1 | 1 | 0 |
| Health snapshot refreshes | 48 | 1 | 1 | 0 |
| Component refresh invocations | 1,272 | 122 | 122 | 0 |
| Count-date row writes | 488 | 26 | 26 | 0 |
| Total/health singleton writes | 72 | 2 | 2 | 0 |
| Dynamics maintenance queries | **1,328** | **125** | **125** | **0** |
| Sync-state UPDATEs | **3,984** | **436** | **436** | **0** |
| Maintenance PostgreSQL transactions | **12,920** | **6,470** | **1,862** | **0** |

| Operation / 30 days | Production default | Optimized default | Optimized + 300s wait | Testing default |
| --- | ---: | ---: | ---: | ---: |
| Supervisor cycles | 43,200 | 43,200 | 8,640 | 0 |
| Component refresh invocations | 38,160 | 3,660 | 3,660 | 0 |
| Count-date row writes | 14,640 | 780 | 780 | 0 |
| Total/health singleton writes | 2,160 | 60 | 60 | 0 |
| Dynamics maintenance queries | **39,840** | **3,750** | **3,750** | **0** |
| Sync-state UPDATEs | **119,520** | **13,080** | **13,080** | **0** |
| Maintenance PostgreSQL transactions | **387,600** | **194,100** | **55,860** | **0** |

With those assumptions, recommended optimized settings reduce Dynamics
maintenance queries by **90.6%**, sync-state updates by **89.1%**, and maintenance
transactions by **85.6%**. The previous audit's 1,280/day illustrative query figure
under-counted health's boundary request; 1,328/day is the model used here.
No savings are promised for provider spend outside these maintenance reads, and
these counts do not imply an automatic provisioned-tier or invoice reduction.

### Derivation and uncertainty

Let C=cycles, D=discovery runs, P=total successfully processed discovery pages,
A=count-refresh invocations, K=successfully counted dates, T=total refreshes,
H=health refreshes. For the successful code paths reviewed:

- Base cycle = one advisory-lock acquisition transaction + due-plan transaction
  + two refresh-version transactions = **4C**. Closing a session after the earlier
  commit is not counted as another transaction if no new SQL transaction began.
- Discovery = **4D+2P** transactions; with one page each this is 6D. It writes
  start, interval, cursor/watermark and finish state even for an empty page.
- Creation counts = **4A+K** transactions. Total = **6T**; health = **6H**.
- Consequently transactions = **4C+6D+4A+K+6T+6H** in the one-page model.
  Sync-state UPDATEs = **4D+2A+2T+2H**. These count transactions/row updates,
  not SQL statements, WAL bytes, physical I/O or CPU time.
- Dynamics queries = P + count-query requests + T + health-query requests.
  The model uses P=D, count-query requests=K and health-query requests=2H.
  OAuth POSTs, SDK discovery/auth, newsletter and direct web requests are separate.

Source: [cycle plan/version reads](../backend/app/workers/maintenance_refresh.py#L80),
[lock/database helpers](../backend/app/services/maintenance_observations.py#L103),
[refresh paths](../backend/app/services/maintenance_observations.py#L250),
[health collection](../backend/app/services/maintenance_data_health.py#L86).

Midnight can add a yesterday-finalization row/query beyond the simplified count
model (roughly one/day, subject to recount alignment), hence up to about 30 extra
count-row writes/transactions/queries in a nominal month. Bootstrap populates
missing dates (up to 14 by current worker window) and discovery observations;
retention deletes and observation upserts depend on arrivals/age, not live row
counts. Multi-page discovery adds requests, page transactions/checkpoints and
row writes. Health/count splitting can greatly exceed one aggregate query.
The current default per-attempt budgets are 10 discovery pages, 64 creation
count requests and 256 health requests; total uses one query. They are not a
whole-application daily quota.

Permanent errors are retried on due cycles; health has a five-minute suppression
window. Optimized success cadences do not impose a 24-hour failure backoff. Large
responses and failed attempts consume time, change retry opportunities and can
remove most of the nominal savings. Multiple idle worker processes still perform
lock attempts even though the shared lock suppresses simultaneous cycles.

### Health-query sensitivity (same healthy scheduling assumptions)

Large Dataverse populations can require many split aggregates. The prior table is
not a production-sized health-query measurement. Let B be requests per successful
health refresh, including the boundary lookup, while retaining other simple-model
assumptions:

| B | Production Dynamics / day | Optimized Dynamics / day | Production / 30 days | Optimized / 30 days |
| --- | ---: | ---: | ---: | ---: |
| 2 | 1,328 | 125 | 39,840 | 3,750 |
| 64 | 4,304 | 187 | 129,120 | 5,610 |
| 128 | 7,376 | 251 | 221,280 | 7,530 |
| 256 | 13,520 | 379 | 405,600 | 11,370 |

Formula: production 1,232+48B; optimized 123+B. These are hypothetical successful
budgets, not proof each population completes within 120 seconds or 256 requests.
Creation-count splits and multi-page discovery add separately. Calibrate with
existing `requests_last_refresh` and sanitized job logs before claiming actual
provider savings. Do not run an extra production refresh to obtain a benchmark.

### Work outside maintenance

| Source | Production / optimized | Testing default | Daily/monthly interpretation |
| --- | --- | --- | --- |
| Newsletter | Hourly scheduler checks; one intended weekly capture. Roughly up to 24 saved-observation reads/day/web process, except pre-due Monday hours; about 4–5 intended capture requests per 30 days. | No scheduler or navigation catch-up. | Extra user reads/restarts and web replicas add checks; competing schedulers can duplicate API calls despite unique saved key. Manual due capture still works. |
| OAuth for Dynamics | Demand-driven token cache per process. | No maintenance/newsletter token requests; intentional live actions can acquire tokens. | Depends on token lifetime and work. A one-hour lifetime with continuously active worker is about 24 token POSTs/day, not one per Dynamics request. |
| Legacy account mirror | `/metrics` can still replace up to 1,000 rows per eligible request; automatic source fetch cache lasts five minutes. Legacy account GET can initiate a larger mirror. | Automatic rebuild suppressed. | For R rebuilds of N rows: approximately R×N inserts and replacement deletes; Dynamics pages only on actual source load. Optimized profile alone does not remove this path. |
| Website / GA4 | Request-driven, persisted stale threshold 30 minutes per range; force actions bypass source cache. | Saved or explicit refresh. | With continuous demand, nominal 48 refreshes/day/range before races/force actions; each has a GA4 report plus variable Dynamics pages/lookups. No users means zero request-driven refreshes. |
| Service-line GA4 / Dynamics | Request-driven, six-hour stale threshold. | Saved or explicit refresh. | Nominal four/day under continuous demand; each may scan history since 2022. No monthly fixed count without page volume/callers. |
| Search Console | Request-driven, six-hour stale threshold. | Saved or explicit refresh. | After bootstrap, one date-availability query plus up to three recent-month queries/load, plus missing months, discovery/auth traffic. Nominal up to four loads/day under continuous demand; not a hard maximum. |
| QuickBooks | Request-driven 15-minute memory TTL per organization/process. | Saved or explicit refresh. | 2×number-of-months report requests/load before retries; default 2021 start through November 2026 = 71 months, **142 requests/load**. 96 loads/day at continuous demand would mean 13,632 requests/day/process/org before retries; actual near-idle traffic can be zero. |
| Harvest | Request-driven 30-minute stale cache; billable report direct requests. | Saved or explicit refresh. | Pages are based on entries/2,000 and requested date range, four concurrent pages after first. Overlapping report keys can repeat history. No defensible fixed daily/monthly total from source. |
| Automatic enrichment | E accepted deliveries, S paid eligible invocations, F fallback searches. | Disabled deliveries do not reach provider/history. | Normally Dynamics GETs E; PATCHes at most E; Seamless S+F (0≤F≤S). History transactions approximately 3E+S+F, with E inserts and 2E+S+F updates. Delivery outcomes, interruptions and persistence failures vary. API requests are not verified billing credits. |
| FRED | Nine series/load, six-hour memory TTL. | Saved or explicit refresh. | Nominal 36 downloads/day under continuous demand/process, zero with no requests. |
| OpenAI | One request per intentional chat submission. | Same intentional functionality. | No scheduled calls. Token/provider cost is user-dependent. |
| Account/client/list/software operations | Intentional API activity, same business functions. | Same intentional activity; speculative prefetch now suppressed. | Page count, metadata, CRUD, user auth and explicit actions determine work. |

Testing zeros in maintenance tables do not mean zero PostgreSQL or infrastructure
activity: startup authentication verification, saved-data reads, manual actions,
existing lazy business-schema initialization, PostgreSQL's own maintenance and
provisioned hosting all remain. No production bill or time-windowed statistics
were available to validate dollar savings.

## Exact deployment configuration templates — not applied

These templates identify exact new values. Preserve existing secret/database/
provider settings; actual service IDs, backend HTTPS origin, deployed process count
and environment-group overrides must be verified externally before release.

Apply the following policy values to the **Render web backend and maintenance
worker**, and any existing newsletter/maintenance cron process:

| Variable | Legacy production | Optimized | Testing |
| --- | --- | --- | --- |
| `BACKGROUND_PROCESSING_PROFILE` | `production` | `optimized` | `testing` |
| `BACKGROUND_PROCESSING_ENABLED` | `true` | `true` | `false` |
| `NEWSLETTER_SCHEDULER_ENABLED` | `true` | `true` | `false` |
| `AUTO_CACHE_REFRESH_ENABLED` | `true` | `true` | `false` |
| `AUTOMATIC_ENRICHMENT_ENABLED` | `true` | `true` | `false` |
| `FRONTEND_POLLING_ENABLED` | `true` | `true` | `false` |

Set schedules identically on web/worker processes that read Home/service freshness:

| Variable | Legacy production | Optimized recommendation | Testing (valid but inactive) |
| --- | --- | --- | --- |
| `MAINTENANCE_REFRESH_INTERVAL_SECONDS` | `60` | `300` | `300` |
| `MAINTENANCE_DISCOVERY_SECONDS` | `120` | `900` | `900` |
| `MAINTENANCE_TODAY_SECONDS` | `180` | `3600` | `3600` |
| `MAINTENANCE_TOTAL_SECONDS` | `3600` | `86400` | `86400` |
| `MAINTENANCE_RECONCILE_SECONDS` | `21600` | `86400` | `86400` |
| `MAINTENANCE_DATA_HEALTH_SECONDS` | `1800` | `86400` | `86400` |

Only global/cadence settings are consumed by the maintenance loop; newsletter,
enrichment and browser switches primarily affect web/API behavior. Sharing an
explicit policy avoids divergent defaults without requiring extra credentials on
the worker. Keep its reviewed `DATABASE_URL` and Dynamics read identity. This
review did not copy web provider secrets to a worker.

Vercel **frontend build** settings for the environment being deployed:

| Variable | Legacy production | Optimized | Testing |
| --- | --- | --- | --- |
| `REACT_APP_BACKGROUND_PROCESSING_PROFILE` | `production` | `optimized` | `testing` |
| `REACT_APP_BACKGROUND_PROCESSING_ENABLED` | `true` | `true` | `false` |
| `REACT_APP_FRONTEND_POLLING_ENABLED` | `true` | `true` | `false` |
| `REACT_APP_API_BASE_URL` | Retain reviewed backend HTTPS origin | Same intended production backend | Separate reviewed testing backend origin |

Do not put unprefixed backend switches or secrets into the static frontend and
expect them to control workers. Do not put `REACT_APP_` variables only on Render
and expect an existing Vercel build to change. In this CRA project these values
are embedded into the JS build, so changing them requires a new frontend build/
deployment. Vercel environment changes do not modify previous deployments.
[Official Vercel environment documentation](https://vercel.com/docs/environment-variables).

Render must apply changed process settings through a deployment/restart; “Save
only” waits for the next deploy. Check service-level and linked-group overrides
before activation. [Official Render environment documentation](https://render.com/docs/configure-environment-variables).

Recommended existing layout, with no service/tier changes authorized here:

- Web root `backend`: build `pip install -r requirements.txt`; start
  `python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT"`.
- Worker root `backend`: same backend requirements; start
  `python -m app.workers.maintenance_refresh`. Keep one intended owner.
- If Render root is repository root: install `backend/requirements.txt` and use
  `backend.app.main:app` / `backend.app.workers.maintenance_refresh` module paths.
- Vercel root `frontend`, existing CRA setup: install from lockfile, `npm run build`,
  output `build`; retain existing rewrite. Preview domains still need a permitted
  backend CORS origin; arbitrary preview domains are not automatically allowed by
  the existing fixed allowlist. Do not broadly loosen CORS as a rollout shortcut.
- Testing: suspend the continuously supervised maintenance service and scheduled
  maintenance/newsletter ownership **after separate approval**. The disabled
  process exits safely but leaving a continuously restarted service is not an
  infrastructure saving. Keep web available for manual/saved reads. Do not place
  `--manual` bypass commands on a recurring schedule.

The initial implementation/review required no migration. **The blocker remediation requires the additive `report_refresh_state` table/index before backend startup**, as described in the current assessment below. Existing authentication and business schema readiness remain prerequisites.

## Safe deployment order and rollback

No production rollout is recommended until RB1/RB2 and operational gates close.
Once approved, use this order:

1. Record the current release IDs and redacted effective settings on **each**
   service, plus backend/Vercel origin mapping and external flow owners. Confirm
   business acceptance of the new freshness and the identity/permissions used.
2. Validate fixes in an isolated environment with synthetic data/mocked providers.
   Keep both test database variables explicitly on loopback. Verify process count,
   proxy/browser deadlines, simultaneous refresh behavior and old-cache survival.
3. Deploy backend code first in legacy production mode to preserve enabled
   behavior; validate authenticated policy endpoint availability before deploying
   the new frontend. Existing live-flow behavior remains enabled during this step.
4. Deploy matching frontend; verify login, all dashboard areas, explicit actions,
   409 instructions and saved-data notices with approved nonproduction fixtures.
5. Activate optimized settings on web and worker together, with 300-second wait,
   after verifying cursor/retention coverage. Restart/redeploy relevant processes;
   reload clients. Do not clear checkpoints or run forced bulk catch-up.
6. Observe existing logs and counter deltas for an approved window. Confirm one
   maintenance owner, expected cadence, no repeated failures, and no API/credit
   spikes. Do not use real paid enrichment or historical refresh as a health probe.

Rollback restores recorded code releases **and** effective variables. Setting the
profile back to `production` does not undo explicit false switches or 86,400-second
interval overrides. Restore the entire old matrix/overrides deliberately. Restore
frontend first or together with an older backend; new frontend against a backend
without the policy endpoint intentionally pauses polling. Keep saved reports and
pending sync state. Reenable scheduler/flow ownership only after checking stale
coverage and credits; disabled deliveries are not automatically replayed.
This is an explicit operational acceptance gate: changing to optimized while a
300-second worker still has a different web health cadence can produce misleading
staleness warnings; verify both processes with the configuration command below.

The new survey authorization restriction must not be bypassed to hide a caller
permission issue; review intended access before reverting that behavior.

## Post-deployment validation commands — provided, not executed against services

In each relevant Render service shell, this prints policy and intervals only,
without initializing a database or calling providers (module prefix below assumes
root `backend`):

```bash
python - <<'PY'
import json
from dataclasses import asdict
from app.background_processing import background_config
from app.services.maintenance_observations import MaintenanceConfig
from app.workers.maintenance_refresh import WorkerConfig
print(json.dumps({
    "policy": asdict(background_config()),
    "maintenance": asdict(MaintenanceConfig.from_env()),
    "worker": asdict(WorkerConfig.from_env()),
}, sort_keys=True))
PY
```

From an approved client, using already-issued credentials and the verified backend
origin; do not use `curl -v` or echo credentials:

```bash
curl --fail --silent --show-error "$BACKEND_URL/"
curl --fail --silent --show-error "$BACKEND_URL/processing-config" \
  -H "Authorization: Bearer $REVIEW_TOKEN"
```

These routes do not initiate provider work; the authenticated route can read auth
state. Also verify missing authorization returns 401. **Do not** use a missing
Home snapshot, report `refresh=true`, enrichment endpoint or worker `--once` as
an allegedly read-only production probe: those can contact providers when enabled.
In a testing environment with mocked providers, confirm disabled machine delivery
returns the documented 200 without provider/history activity and real manual
buttons use explicit refresh semantics.

For passive PostgreSQL comparison, only if a read-only connection is separately
approved, capture these at two timestamps without resetting statistics:

```bash
PGOPTIONS='-c default_transaction_read_only=on' \
psql "$READONLY_AUDIT_DATABASE_URL" -X -v ON_ERROR_STOP=1 <<'SQL'
SELECT clock_timestamp(), datname, stats_reset, xact_commit, xact_rollback
FROM pg_stat_database WHERE datname = current_database();
SELECT relname, n_tup_ins, n_tup_upd, n_tup_del
FROM pg_stat_user_tables
WHERE relname IN ('maintenance_sync_state','maintenance_account_observations',
  'maintenance_account_creation_counts','maintenance_total_account_snapshot',
  'maintenance_data_health_snapshot','account_enrichment_history',
  'account_data_quality_cache') ORDER BY relname;
SELECT sync_key, status, last_started_at, last_succeeded_at,
       requests_last_refresh, rows_last_refresh
FROM maintenance_sync_state ORDER BY sync_key;
SQL
```

Transaction totals include other application/system work and the inspection
itself; compare deltas with job logs/callers rather than raw cumulative counts.
No validation command here has been executed against Render, Vercel, production
PostgreSQL, Power Automate or a live provider during the review.

## Nonblocking limitations and future opportunities

- Memory-only saved reports disappear on restart and differ across processes.
  No existing SQL cache was converted into a memory-only cache. Missing reports
  explicitly request manual refresh; they do not silently invent zero history.
- Testing permits intentional live lookup/CRUD/manual paid actions; it is not a
  tenant sandbox or network-egress policy. Use separately reviewed nonproduction
  data/identities. Feature switches alone cannot make production credentials safe
  for arbitrary manual testing.
- Enabled newsletter schedulers remain per web process and can duplicate a due
  provider fetch. Keep intended scheduler ownership under operational review.
- Automatic enrichment still has existing non-atomic attempted-flag checks and
  local JSON credit accounting. Atomic credit reservations/idempotency remain
  future paid-operation work; no new automated enrichment sweep was introduced.
- Failure backoff, runtime DDL, connection pooling, Home-version read overhead,
  legacy metrics SQL replacement and historical incremental caches remain future
  optimization opportunities. They are not claimed fixed by a slower profile.
- New survey Management authorization can reject formerly permitted callers;
  current UI placement supports that restriction, but external clients need review.
- Live billing, Dataverse quotas, actual provider privileges, upstream flows,
  database triggers and actual service topology cannot be certified from source.

## Review validation results

Full regression results and review delta inventory follow below. These replace
any earlier release-readiness inference from the implementation-only check counts;
At that earlier review, NO-GO remained in force even with green tests because RB1/RB2 were characterized,
not resolved.


| Final review check | Result |
| --- | --- |
| Full backend suite (`pytest backend -q`) | **563 passed**, 334 subtests; 2 existing Google SDK Python 3.10 support warnings |
| Full frontend suite | **133 passed**, 21 suites; 1 existing opt-in performance measurement skipped |
| Frontend production build | **Passed**; existing Browserslist data-age notice |
| Python compilation | **Passed** |
| `git diff --check` | **Passed** |

Database fixtures used only the disposable UTF-8 PostgreSQL cluster on loopback
port 55439. Both database environment variables were overridden for test
processes, an inherited Python socket guard rejected external connections, and
provider calls were mocked. No production data or environment files were changed.
The disposable database is stopped after verification.

New regression coverage verifies exact saved-report scope, missing/stale reports,
manual survey/lead opt-in, survey module authorization, saved payload/timestamp
survival through partial provider failure, concurrent force coalescing, frontend
empty-profile validation, speculative-prefetch suppression and same-scope lead
data preservation without mislabeling another period. Separate mocked/fixture
characterization tests reproduce the open Retry-After and shared-refresh-owner
gaps. Those two tests are not evidence that the blockers are resolved.

### Files changed by the release review

The complete feature working tree now contains **49 changed/new files**. The
review changes **16** paths relative to its preserved initial uncommitted snapshot;
all original 41 changed/new paths still exist, with no reset or checkout of their
contents. The implementation-only inventory above plus the additional paths below
identifies the complete feature scope. The untouched feature paths remain as they
were at review start.

- [backend/app/main.py](../backend/app/main.py)
- [backend/app/routes/accounts.py](../backend/app/routes/accounts.py)
- [backend/app/routes/surveys.py](../backend/app/routes/surveys.py)
- [backend/app/services/cache.py](../backend/app/services/cache.py)
- [backend/app/services/dynamics.py](../backend/app/services/dynamics.py)
- [backend/app/services/surveys.py](../backend/app/services/surveys.py)
- [backend/app/test_background_processing.py](../backend/app/test_background_processing.py)
- [backend/app/test_background_release_readiness.py](../backend/app/test_background_release_readiness.py)
- [docs/background-processing-optimization.md](../docs/background-processing-optimization.md)
- [frontend/src/backgroundProcessing.js](../frontend/src/backgroundProcessing.js)
- [frontend/src/backgroundProcessing.test.js](../frontend/src/backgroundProcessing.test.js)
- [frontend/src/components/PEQualifiedLeads.js](../frontend/src/components/PEQualifiedLeads.js)
- [frontend/src/components/PEQualifiedLeads.test.js](../frontend/src/components/PEQualifiedLeads.test.js)
- [frontend/src/components/SurveyComponent.js](../frontend/src/components/SurveyComponent.js)
- [frontend/src/prospectingDashboard.js](../frontend/src/prospectingDashboard.js)
- [frontend/src/prospectingDashboard.test.js](../frontend/src/prospectingDashboard.test.js)


Recommended next decision: approve a focused Phase 1 follow-up for RB1/RB2's
execution/ownership contract, then rerun fault/concurrency tests and a synthetic
staging rehearsal. Obtain flow-owner sign-off before disabling automatic
enrichment on a production flow target. Do not infer deployment approval or
initiate Phase 2 from this report.

## Phase 1 release blocker remediation

**Updated determination: GO for a staged optimized-profile rollout after review and approval of the additive migration and paired deployment.** No confirmed Phase 1 release blocker remains in the tested implementation. This is a code/synthetic-validation assessment, not authorization to deploy or evidence of live provider performance.

This section supersedes the earlier NO-GO and deployment contract. Scope remains
Phase 1: bounded report execution and PostgreSQL ownership, preserving the
uncommitted implementation/review work on `feature/background-processing-optimization`.
No changes were made to production, credentials, environment files, live flows,
Render/Vercel configuration, Git history, or remote branches.

### Root causes and implementation

**RB1 — inconsistent execution lifetimes.** Harvest had a five-minute lease and
thread-based refresh; financial, marketing and other historical reports could
run synchronously behind shorter browser timeouts. A browser timeout did not
stop detached/background work. QuickBooks trusted arbitrary `Retry-After`
values. SDK retry/socket defaults did not provide a shared overall deadline.

**RB2 — insufficient ownership.** Memory locks and `syncing` status fields did
not coordinate independent web processes. Most caches lacked an atomic claim,
execution identity, finite lease and guarded publication. A forced request could
launch another provider sequence, and an abandoned execution could later write.

The implementation uses:

- `backend/app/services/report_refresh.py`: authenticated HTTP coordinator,
  short acknowledgment, authorized status, execution monitoring and shutdown.
- `backend/app/services/report_refresh_store.py`: atomic PostgreSQL claims,
  global execution capacity, leases, progress and fenced completion.
- `backend/app/services/report_refresh_registry.py`: allowlisted collectors and
  canonical validated report parameters; no caller-supplied provider URLs/code.
- `backend/app/refresh_limits.py`: validated execution/request/database budgets,
  HTTPX/requests integration and explicit SDK deadline options.
- `backend/app/workers/report_refresh.py`: finite spawned execution process with
  an independent hard watchdog; blocking SDK threads cannot outlive it.
- `frontend/src/reportRequests.js`: short requests, bounded status polling,
  saved-data callbacks, terminal errors, and a final saved-only read.

All deployed HTTP report routes receive an injected `Request` and enter this
contract. Direct trusted Python calls retain their original function interfaces
for compatibility with service tests and operator code; those old service
helpers are not an alternative HTTP endpoint. Do not schedule old raw refresh
helpers externally: use the coordinator or bounded maintenance worker.

### Execution contract and integration limits

| Operation | Class and response | Total provider/processing deadline | Individual external request |
| --- | --- | --- | --- |
| Harvest employee productivity and billable breakdown | Background; HTTP 202 + status | 300 seconds | 15 seconds, further bounded by remaining time |
| QuickBooks financials | Background; HTTP 202 + status | 300 seconds | 15 seconds; at most two additional 429 retries, each delay <=10 seconds and strictly less than remaining time |
| Service-line and website marketing (GA4/Dynamics) | Background; HTTP 202 + status | 300 seconds | GA4 retry disabled and RPC deadline supplied; HTTP 15 seconds |
| Google Search Console | Background; HTTP 202 + status | 300 seconds | 15-second socket/request watchdog; explicit query retries disabled |
| Dynamics historical/project/sales/sector, qualified leads, conversion, surveys, FRED | Background; HTTP 202 + status | 300 seconds | 15 seconds |
| Legacy account data-quality mirror | Background; HTTP 202 + status; legacy `/metrics` retains its saved-data HTTP 200 + status metadata | 300 seconds | 15 seconds; existing page/request parameters retained |
| Newsletter due capture (manual, page or scheduler) | Background; shared organization/report ownership | 300 seconds | 15 seconds |
| Sophie Home missing/manual total snapshot | Background; Home saved snapshot + status metadata | 300 seconds | 15 seconds; existing total advisory lock retained |
| Maintenance discovery, total and creation-count components | Standalone worker, sequential components | 300 seconds **per component**, not per whole cycle | 15 seconds; existing narrower page/count budgets remain |
| Maintenance Data Health | Standalone worker | Existing 120-second collection cap inside the 300-second component budget | 15 seconds; existing 256-query cap remains |
| Explicit live account/client/list searches, saved report/status/Home reads and legacy metrics | Short synchronous | 10-second application budget | Minimum of 15 seconds and remaining synchronous budget |

Defaults apply equally to manual/automatic/scheduled report refreshes under all
profiles. Spawn/import time, token acquisition, retries, sleeps, pagination and
processing count toward the execution deadline. PostgreSQL statements use a
3-second limit, locks 1 second, connection establishment 2 seconds, with tighter
remaining-budget limits where applicable. A currently running statement/rollback
can take its bounded cleanup time after coroutine cancellation; the standalone
maintenance worker permits up to 3 seconds solely for failure metadata cleanup
while retaining its advisory lock. Child termination/join has at most two
one-second waits. No successful publication is permitted after its deadline.

The request budget counts HTTPX redirect hops/pages, requests-based credential
HTTP and explicit SDK calls. Other integrations do not gain new application
retries. Google query/RPC retries are disabled; credential-library subrequests
remain within the shared request budget and deadline. Search Console discovery/
transport authentication can contain more than one underlying exchange; this
is not a provider billing/credit accounting system.

### Ownership and saved-data architecture

`report_refresh_state` stores one latest execution and last successful JSON
payload per canonical report key. The key includes organization ID, existing
module/data-access boundary, report type/parameters and a digest of configured
provider identity, including the Dynamics application principal and supported nonsecret realm/client aliases. QuickBooks additionally includes the organization's persisted
realm/environment. Only the relevant integration identity participates: a Dynamics-only newsletter cron shares ownership with the web process without needing unrelated QuickBooks/Harvest settings. Search Console uses its actual `GOOGLE_SEARCH_CONSOLE_SITE_URL` setting. Tokens and credential secrets are not part of keys or status.
There are no finer per-user report ACLs in these existing routes; future ACLs
must be incorporated into this identity before adding restricted reports.

Claim acquisition uses a PostgreSQL transaction/advisory lock, row locking and
UPSERT, including the global capacity check. Each claim receives a fresh UUID.
A duplicate automatic/manual/forced request returns the active execution rather
than starting work. Default lease is 300 + 10 seconds; it is finite, without
heartbeats extending the deadline. Expired ownership is recoverable on a later
request, including after abrupt process loss. Failed automatic work backs off
for 300 seconds; explicit manual retries can retry immediately once ownership
has ended. Capacity exhaustion returns busy metadata and requires a later
explicit retry; this is not an unbounded durable job queue.

All legacy SQL used inside an execution checks the execution ID and deadline
before work/commit, with a row lock guarding the publication transaction.
Search Console and the legacy account mirror stage provider results, then publish their legacy SQL rows and canonical success/payload in one transaction. A failed, oversized or expired publication rolls back both, preserving the previous mirror/report. Active duplicate claims can read the existing lease while publication holds its row lock; progress updates are best effort and do not kill an otherwise healthy publication.

Canonical payload completion additionally uses a conditional SQL update with
execution ID, running status and database-clock deadline. Stale owners cannot
publish after replacement. Failure, timeout, interruption and oversize payloads
retain the previous successful payload and success timestamp. QuickBooks token
rotation also matches organization, realm and prior refresh token, protecting
newer connections and other organizations.

Existing maintenance watermarks, cursors, page limits, retention checks,
component/cycle advisory locks and incomplete interval recovery remain. The
manual Home total path uses the same total advisory lock as the worker. After
restart, incomplete maintenance resumes through the existing due plan; report
jobs instead report interruption/expiry and can be retried. No pending interval
is silently finalized or cleared.

### Browser behavior and profiles

The original policy/profile and cadence tables above remain effective, including
the global veto and testing default of no unattended processing. Production and
optimized profiles keep automatic enrichment and newsletter eligibility enabled.
The optimized worker interval remains an **explicit**
`MAINTENANCE_REFRESH_INTERVAL_SECONDS=300`; the default is still 60.

Manual `refresh=true` returns promptly with `refresh.execution_id`, `status_url`,
`remaining_seconds`, request usage/limit and `has_saved_data`. An acknowledgment
is not a successful report. `/refresh-status/{report_key}` requires user auth,
organization and report-module access; an old execution ID reports superseded.
Status contains no report data or credentials. Report URLs retain their filters
and successful payload fields, with added refresh/freshness metadata.

Individual browser requests are capped at 15 seconds. After an explicit manual
refresh, status polling runs every two seconds even with testing/polling disabled,
up to the server's remaining execution time plus one second (maximum 601
seconds). It stops on completion, failure, interruption, supersession, deadline,
authorization/network failure or abort. The last saved report remains visible;
missing data is not presented as a newly observed zero. Automatic polling still
requires effective backend **and** frontend permission. Legacy five-second
sync polls do not run alongside managed refresh polling.

The final report read sends `refresh=false` and `X-Report-Saved-Only: true`, which
prevents accidental follow-up work. Closing a browser does not own/cancel the
server execution; retrying discovers the same claim. No request timeout was
increased to accommodate long provider work. A previous failed refresh does not
prevent navigation from displaying its saved data. Saved age remains stale when
appropriate; reading it does not reset the success timestamp.

Home's warning Refresh action explicitly refreshes the total Account count,
including testing mode; it preserves other saved Home snapshots. Discovery,
creation counts and Data Health retain the bounded operator maintenance-worker
manual path, not an unrestricted historical HTTP rebuild. Home focus/coverage
polling reads snapshots and does not force refreshes. The legacy `/metrics`
page now reads its bounded 1,000-row saved account sample from PostgreSQL if
executor memory is unavailable. When automatic processing is enabled, it submits
a bounded owned `legacy_metrics` refresh with the original 1,000-account limit
and five-minute eligibility. A shared mirror-resource guard serializes it against
full `legacy_quality` refreshes, even across organizations/processes using the
same provider scope. A competing full-versus-limited operation receives busy rather than a false
completion; it can be explicitly retried. Testing and saved-only reads submit no
work. Explicit full refresh remains on the account-data-quality page.
Short lookup stale caches likewise do not detach loaders from their deadlines.

Newsletter schedulers check saved weekly observations before submitting work;
multiple web schedulers share the same capture ownership. A provider failure
fails the execution and preserves saved observations rather than being recorded
as successful catch-up. Testing never schedules/catches up automatically.
Power Automate's disabled terminal-success contract and enabled enrichment
logic are unchanged. Actual flows/retry conditions and external processed flags
remain unverified from this repository; the earlier recovery guidance still
applies. No live flow was modified or invoked.

### Configuration additions

Integer values only; invalid/empty/out-of-range values fail validation. Apply the
same values to **Render web and maintenance/newsletter processes**. There are no
new Vercel variables; retain the corresponding `REACT_APP_` profile/global/polling
values in the deployment matrix above. No secrets belong in the frontend.

| Variable | Default | Accepted range | Recommended initial deployment |
| --- | --- | --- | --- |
| `REFRESH_HTTP_TIMEOUT_SECONDS` | 15 | 1–30 | 15 |
| `REFRESH_TOTAL_TIMEOUT_SECONDS` | 300 | 15–600 | 300 |
| `REFRESH_SYNC_TIMEOUT_SECONDS` | 10 | 2–10 | 10 |
| `REFRESH_MAX_REQUESTS` | 512 | 1–4,096 | 512 |
| `REFRESH_MAX_RETRIES` | 2 | 0–3 | 2 |
| `REFRESH_MAX_RETRY_DELAY_SECONDS` | 10 | 0–30 | 10 |
| `REFRESH_DB_TIMEOUT_MS` | 3000 | 100–5,000 | 3000 |
| `REFRESH_LEASE_GRACE_SECONDS` | 10 | 10–30 | 10 |
| `REFRESH_MAX_CONCURRENT_EXECUTIONS` | 2 | 1–8 | **1 on a small Render instance**; capacity is shared across web processes |
| `REFRESH_FAILURE_BACKOFF_SECONDS` | 300 | 30–3,600 | 300 |
| `REFRESH_MAX_PAYLOAD_BYTES` | 16777216 | 1,024–33,554,432 | 16777216 (16 MiB) |

Existing `MARKETING_METRICS_SYNC_STALE_SECONDS` (1800),
`SEARCH_CONSOLE_CACHE_TTL_SECONDS` (21600),
`SERVICE_LINE_METRICS_SYNC_STALE_SECONDS` (21600),
`EMPLOYEE_PRODUCTIVITY_SYNC_STALE_SECONDS` (1800), and
`DATA_QUALITY_SYNC_STALE_SECONDS` (3600) remain positive integer freshness
overrides and now govern both coordination and saved readers. Total snapshot
freshness follows `MAINTENANCE_TOTAL_SECONDS` in both layers. Other report TTLs
are listed in the allowlisted registry; these TTLs are demand-driven eligibility,
not new schedules. Limits never enable disabled unattended work.

### Migration, deployment and rollback — instructions only

One additive table and partial active-lease index are required. There is no
backfill, destructive migration, production row update, database tier change or
new service. Existing auth/business schemas must already be ready. Startup
checks that the refresh schema exists before accepting traffic.

From repository root, with the operator's reviewed target already selected in
`DATABASE_URL`, use literal verified target names in the two arguments:

```bash
# Read-only prerequisite verification; exits 2 if absent.
python -m backend.app.workers.report_refresh_schema
# Separately approved additive migration; target database/schema must match.
python -m backend.app.workers.report_refresh_schema --apply \
  --expected-database "$EXPECTED_DATABASE" --expected-schema "$EXPECTED_SCHEMA"
python -m backend.app.workers.report_refresh_schema
```

With Render root `backend`, use `app.workers.report_refresh_schema` instead.
The migration command does not seed business/auth data or contact providers.
The database role needs table/index creation for the migration; runtime needs
SELECT/INSERT/UPDATE on the new table in addition to existing privileges.

1. Review the migration and paired frontend/backend artifact; verify the actual
   PostgreSQL database/schema, app role privileges and small-instance memory.
2. During an approved release window, stop new report refresh initiation and
   drain legacy executions. Apply the additive migration before new backend startup.
3. Publish the backward-compatible frontend helper, then replace **all** old web
   processes with this backend promptly in the same window. Avoid manual report
   refreshes during mixed versions. Old backend processes do not participate in
   the new ownership protocol and must not overlap new refresh execution.
4. Restart the maintenance worker with matching optimized cadence/limits and
   explicit 300-second interval. Keep the original web/worker start commands;
   short-lived executors are spawned inside existing services, not a new Render
   service. Frontend variable changes require rebuilding the Vercel artifact.
5. Resume report activity after both artifacts are ready; validate saved reads,
   one scoped manual refresh and terminal status, then observe errors/latency and
   due-plan logs. Do not enable testing flags on production machine delivery
   without the separately reviewed Power Automate recovery procedure.

Testing configuration uses the existing testing matrix (all unattended switches
false) plus the valid limits above. Suspend a continuously supervised disabled
worker only after operational approval; an exited process repeatedly restarted
by a supervisor does not save provisioned infrastructure cost.

For rollback, stop initiating refreshes, shut down new executors gracefully and
verify no active ownership/provider processes remain (or allow total deadline
plus lease grace to expire). Restore the paired previous artifacts/configuration;
retain the additive table and its saved reports. **Do not drop the table or
rewrite snapshots as a rollback step.** Older code may show older legacy saved
reports because new canonical payloads are in the new table. A full code rollback
also restores the old deadline/ownership gaps; use disabled unattended policy and
avoid expensive manual refreshes until the cause is addressed. Policy-only
rollback to `production` retains the execution safety fixes and restores legacy
cadences; it is not the same as rolling back code.

Read-only post-release checks (provided, not run against production):

```bash
python -m backend.app.workers.report_refresh_schema
curl --fail --silent --show-error --max-time 15 \
  -H "Authorization: Bearer $CAMOIN360_TOKEN" "$API_BASE_URL/processing-config"
curl --fail --silent --show-error --max-time 15 \
  -H "Authorization: Bearer $CAMOIN360_TOKEN" -H 'X-Report-Saved-Only: true' \
  "$API_BASE_URL/company-financials?refresh=false"
# Use a key/ID from an authorized explicit refresh, not a fabricated key.
curl --fail --silent --show-error --max-time 15 \
  -H "Authorization: Bearer $CAMOIN360_TOKEN" \
  "$API_BASE_URL/refresh-status/$REPORT_KEY?execution_id=$EXECUTION_ID"
PGOPTIONS='-c default_transaction_read_only=on' psql "$DATABASE_URL" -X -c \
  "SELECT report_type,status,trigger,requests_used,request_limit,deadline_at,lease_expires_at,last_success_at FROM report_refresh_state ORDER BY started_at DESC LIMIT 20"
```

A missing saved report legitimately returns 409; provider configuration/refresh
failure is not a reason to force a new refresh in a health check.

### Workload implications and remaining limits

The maintenance model above remains valid: optimized 300-second interval gives
288 wake-ups/day (8,640/30-day month), versus production's 1,440 (43,200), with
96 discovery, 24 today's-count and one each total/reconciliation/Data Health due
execution per healthy day, plus midnight recovery/bootstrap/retry variability.
Testing has zero unattended maintenance/provider executions. Explicit manual
work, auth/saved reads, external enrichment delivery and PostgreSQL maintenance
remain activity-dependent.

Distributed ownership removes per-process duplicate refresh sequences for the
same key. Eligibility is now shared, including financial/FRED previously stored
only in memory. No traffic means no request-triggered reports. Newsletter keeps
weekly due capture and at most hourly saved-state checks per scheduler process.
The legacy metrics page preserves its enabled bounded 1,000-account refresh, now with shared ownership and five-minute eligibility. It adds no unattended work under testing or saved-only requests.

New overhead per successful report is one claim transaction, one completion
transaction, and progress writes at most once per five seconds (roughly at most
60 per default five-minute execution). Status polling performs a saved state
transaction every two seconds while followed (roughly 150 per default manual
execution); financial identity adds a scoped connection lookup. Most fast reports
need only a few polls/writes. These are activity-dependent, not new idle loops.
No dollar savings were measured and provisioned Render/PostgreSQL charges do
not change automatically.

Nonblocking limitations/future work:

- Real provider latency/quotas, deployed proxy timeouts, instance memory and live
  Power Automate behavior were not exercised. Initial historical loads can fail
  the 300-second/512-request cap; saved data survives and error/status is explicit.
  Provider-specific chunked historical imports remain future work, not Phase 1.
- Separate children do not share the web process's in-memory Dynamics access-token cache. Each distinct refresh may therefore add an OAuth request; token and report requests still count toward its budget. QuickBooks can reuse its persisted valid access token. This is a bounded active-use tradeoff, not new idle activity.
- Spawned children trade some import/RSS overhead for hard cancellation. Use one
  concurrent execution initially on a small instance; the test used two web
  processes and shared capacity two. Production memory sizing still needs
  observation on the actual approved service.
- Hard interruption during a QuickBooks OAuth token response can require operator
  reconnection if a rotated token was not durably saved. No retry storm is created
  by a 429 delay beyond the execution budget.
- There is no always-running queue consumer. Interrupted jobs are discoverable,
  bounded and recoverable through later authorized requests; they are not silently
  restarted while testing is idle. Maintenance recovery remains independent.
- Latest payload retention is per distinct organization/parameter key, with a
  bounded per-payload size, not a total disk quota/eviction strategy. Review growth
  before high-volume multi-tenant use. No new cleanup scheduler was introduced.
- Existing intentional CRUD, chat and enrichment contracts are preserved; this
  report execution framework does not redesign them or external machine flows.

### Remediation file inventory

The following files were added or changed during blocker remediation, compared
with the preserved pre-remediation working-tree snapshot. No existing file was
deleted. The previous inventory describes the earlier Phase 1 work.

- `backend/app/background_processing.py`
- `backend/app/database.py`
- `backend/app/main.py`
- `backend/app/refresh_limits.py`
- `backend/app/report_refresh_schema.py`
- `backend/app/routes/accounts.py`
- `backend/app/routes/company_financials.py`
- `backend/app/routes/economic_indicators.py`
- `backend/app/routes/employee_productivity.py`
- `backend/app/routes/maintenance.py`
- `backend/app/routes/marketing.py`
- `backend/app/routes/metrics.py`
- `backend/app/routes/surveys.py`
- `backend/app/routes/test_maintenance_home.py`
- `backend/app/services/cache.py`
- `backend/app/services/dynamics.py`
- `backend/app/services/maintenance_observations.py`
- `backend/app/services/newsletter.py`
- `backend/app/services/quickbooks.py`
- `backend/app/services/report_refresh.py`
- `backend/app/services/report_refresh_registry.py`
- `backend/app/services/report_refresh_store.py`
- `backend/app/services/search_console.py`
- `backend/app/services/service_line_metrics.py`
- `backend/app/services/test_newsletter.py`
- `backend/app/test_background_processing.py`
- `backend/app/test_background_release_readiness.py`
- `backend/app/test_report_execution.py`
- `backend/app/testing_support.py`
- `backend/app/workers/maintenance_refresh.py`
- `backend/app/workers/report_refresh.py`
- `backend/app/workers/report_refresh_schema.py`
- `docs/background-processing-optimization.md`
- `frontend/src/apiClient.js`
- `frontend/src/backgroundProcessing.js`
- `frontend/src/components/BillableBreakdownCard.js`
- `frontend/src/components/CompanyFinancials.js`
- `frontend/src/components/ContractBacklogSelected.js`
- `frontend/src/components/EconomicIndicators.js`
- `frontend/src/components/EmployeeProductivity.js`
- `frontend/src/components/MaintenanceHome.js`
- `frontend/src/components/MarketingMetrics.js`
- `frontend/src/components/MarketingSource.js`
- `frontend/src/components/NewsletterSubscribers.js`
- `frontend/src/components/ProductivityProjects.js`
- `frontend/src/components/RfpOverallSuccessRate.js`
- `frontend/src/components/SalesOutlook.js`
- `frontend/src/components/SalesOutlookRfp.js`
- `frontend/src/components/ServiceLineFinancials.js`
- `frontend/src/reportRequests.js`
- `frontend/src/reportRequests.test.js`

Earlier uncommitted Phase 1 files preserved byte-for-byte during this remediation:

- `backend/app/services/economic_indicators.py`
- `backend/app/services/harvest.py`
- `backend/app/services/maintenance_data_health.py`
- `backend/app/services/maintenance_home.py`
- `backend/app/services/maintenance_total.py`
- `backend/app/services/surveys.py`
- `backend/app/workers/test_maintenance_refresh.py`
- `frontend/src/App.js`
- `frontend/src/backgroundProcessing.test.js`
- `frontend/src/components/AccountsBySector.js`
- `frontend/src/components/MarketingListConversionAnalysis.js`
- `frontend/src/components/MetricsDashboard.js`
- `frontend/src/components/PEQualifiedLeads.js`
- `frontend/src/components/PEQualifiedLeads.test.js`
- `frontend/src/components/SurveyComponent.js`
- `frontend/src/prospectingDashboard.js`
- `frontend/src/prospectingDashboard.test.js`

### Remediation evidence locations

| Safety requirement | Primary implementation location |
| --- | --- |
| Validated refresh limits and remaining budget | `backend/app/refresh_limits.py:19`, `backend/app/refresh_limits.py:53`, `backend/app/refresh_limits.py:117` |
| Atomic distributed acquisition / capacity / shared mirror guard | `backend/app/services/report_refresh_store.py:65` |
| Ownership fence and guarded/atomic publication | `backend/app/services/report_refresh_store.py:115`, `backend/app/services/report_refresh_store.py:122` |
| Integration-specific identity and canonical parameters | `backend/app/services/report_refresh_store.py:21`, `backend/app/services/report_refresh_registry.py:48` |
| Detached bounded executor and watchdog | `backend/app/workers/report_refresh.py:10` |
| Authenticated report acknowledgment / status | `backend/app/services/report_refresh.py:168`, `backend/app/main.py:156` |
| QuickBooks retry deadline and delay validation | `backend/app/services/quickbooks.py:709` |
| Short browser requests / manual bounded polling | `frontend/src/reportRequests.js:23`, `:38` |
| Cross-process, failure, migration and synthetic deployment tests | `backend/app/test_report_execution.py` |
| Frontend acknowledgment/status/failure regression tests | `frontend/src/reportRequests.test.js` |

### Reproducing the synthetic validation

Use a disposable local PostgreSQL database and the existing development virtual
environment/dependencies. The integration suite reserves two available ports in
55440–55449, spawns two actual Uvicorn processes, and launches real isolated
report executors and a separate maintenance cycle against shared PostgreSQL.
The providers and user identity are synthetic; no production credentials/flows
are needed. Each test uses a UUID schema, which is dropped on cleanup. Run one
backend suite at a time against this disposable cluster.

```bash
export TEST_DATABASE_URL='postgresql://test_user@127.0.0.1:55439/camoin360_test'
export DATABASE_URL="$TEST_DATABASE_URL"
export AUTH_SECRET_KEY='synthetic-test-signing-secret-not-for-production'
venv/bin/python -m pytest backend -q
venv/bin/python -m compileall -q backend/app
# From frontend:
CI=true npm test -- --watchAll=false --runInBand
CI=true npm run build
# From repository root:
git diff --check
```

The executed run additionally inherited a test-only socket egress guard in all
Python subprocesses, allowing only disposable PostgreSQL, local synthetic web
ports and temporary UNIX sockets. A test harness port reuse collision and a
mock response missing its request metadata were corrected during validation;
those failed intermediate runs are not counted as acceptance evidence.

### Final acceptance results and release decision

**GO for a staged optimized-profile rollout, subject to the documented migration
and deployment approval.** RB1 and RB2 are resolved in the tested code. No code
was committed, pushed, merged or deployed. Existing uncommitted work remains.

| Final validation | Result |
| --- | --- |
| Full backend regression suite | **594 passed**, plus **334 passed subtests** |
| Full relevant frontend regression suite | **143 passed**, 22 passed suites; one existing optional performance measurement/test suite skipped |
| CRA production build (`CI=true npm run build`) | Passed; compiled successfully |
| Backend compilation (`python -m compileall -q backend/app`) | Passed |
| Whitespace/diff verification (`git diff --check`) | Passed |
| Actual PostgreSQL/process ownership | Passed simultaneous independent-process claims, duplicate forced requests, full/limited mirror contention, and duplicate acquisition during publication |
| Failure/recovery | Passed lease expiration, stale separate-process publication, SQL fence rejection, provider timeout, retry/request/execution budget exhaustion, interrupted executor and backend restart |
| Browser independence and saved data | Passed real socket disconnection and claim recovery, bounded explicit polling in testing, stale/missing data, preserved payloads/mirrors, saved-only final reads, cross-organization status/data isolation |
| Synthetic Render architecture | Passed two Uvicorn web processes sharing disposable PostgreSQL, real report executors, separate optimized maintenance cycle with explicit 300-second interval, existing advisory-lock coordination, startup/restart and no unattended provider work under testing |
| Additive migration | Passed absent-schema read-only failure, wrong-target rejection, explicit apply and read-only verification |

Provider-specific scope tests also confirm that Dynamics principals and effective
QuickBooks realm aliases affect identity, unrelated integration settings do not
split newsletter ownership, and the actual Search Console site setting scopes
saved results. Real provider calls were mocked; test egress was blocked. The
local PostgreSQL cluster is disposable and is stopped after validation.

Existing nonblocking toolchain warnings: Google libraries warn that Python 3.10
is no longer supported for further updates; Browserslist reports an older local
browser dataset. No dependency/runtime upgrades were bundled into this work.

The remaining nonblocking limitations are the live-flow/performance/memory
verification, large historical loads, bounded capacity/retry behavior, token
rotation interruption and per-key payload retention described above. Future
chunking, cache eviction, pooling and further cost phases were not implemented.
The next step is to review the additive schema migration and paired rollout,
verify the approved instance's capacity, and authorize staging/deployment
separately. Keep the database, existing services and live flows unchanged until
that approval.
