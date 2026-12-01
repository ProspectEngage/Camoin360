# Render maintenance worker and cron optimization audit

## Executive summary

**Recommendation:** keep the Render web backend, PostgreSQL and Vercel frontend;
replace the continuously allocated maintenance worker with an **hourly maintenance
cron**; retain the existing newsletter scheduler in the paid, always-available
backend and eliminate the separate newsletter cron **after verifying backend
availability and weekly capture monitoring**. This is a combination of scheduled
maintenance from Option C and newsletter consolidation from Option B. If Sophie
requires faster operational monitoring, use a 15-minute maintenance cron instead.
Do not embed maintenance in the web backend simply to save a roughly $1 cron
minimum: that adds untested web-resource contention and lifecycle complexity.

The proposed hourly command already exists:

```text
Root directory: backend
Command: python -m app.workers.maintenance_refresh --once
Schedule: 0 * * * *
```

This report authorizes no changes. The cutover is **conditional**, not an
unqualified production GO: confirm accepted hourly freshness, actual runtime/RAM,
backlog progress, startup database side effects and result-based alerting first.
No task in this worker technically needs a permanently running Python process.
Continuous execution is justified only by a tighter monitoring/recovery SLA or a
backlog that cannot drain at the chosen scheduled rate. [W1, W2, O1, O2]

The largest directly billable saving comes from removing the continuously
allocated worker, not slowing its sleep loop. At the public smallest compute
rates, an illustrative current worker + newsletter cron costs about **$8/month**;
an hourly maintenance cron alone costs **$1–$1.15/month** for assumed average
runs of 10 seconds through 10 minutes. This means approximately **$6.85–$7/month
saved**, excluding unchanged web/database/frontend/workspace charges. Actual
service plans, invoices and execution durations were not available. Larger-worker
examples and the complete runtime sensitivity model appear below. [P1, P2]

Important findings:

1. The newsletter cron and FastAPI scheduler do the same weekly observation.
   Shared ownership normally prevents simultaneous duplicate provider sequences;
   the extra cron still has a separate hosting minimum and startup work. [N1–N4, R1]
2. The dual Monday UTC hours are documented as DST coverage, but the pre-9-a.m.
   winter run can create a successful **no-op refresh** whose one-hour TTL then
   suppresses the actual due run. Do not assume the existing two times guarantee
   a 9-a.m. capture. [N1, N2, R1, R2]
3. Newsletter CLI exit zero is not proof of a successful observation: failed
   child work, capacity skips and freshness skips can still produce zero.
   Result/freshness monitoring is necessary before removing redundancy. [N1, R1]
4. `--once` preserves maintenance checkpoints/locks but starts the broad business
   database initializer on every process invocation. It includes DDL, baseline
   migration/seeding and unconditional updates to four named software records.
   A cron is not a PostgreSQL read-only process. [W1, D1]
5. Hourly scheduling reduces diagnostic timeliness; it does **not** disable
   Power Automate enrichment, Seamless dispatch, ordinary account operations or
   other report refreshes. Leave automatic enrichment enabled on the backend.
   [A1, W2, H1]

## Scope, evidence and unverified deployment facts

Read-only source review: local `main`, commit `14e5a3f4`; public Render pricing
and documentation checked on **2026-11-30**. The initial working tree was clean.
Only this requested report was created. No application code, credentials,
production database, service configuration, live provider, Power Automate flow
or deployment was changed. No production job was run. Public documentation
lookups are distinct from authenticated Render/provider API access.

User-supplied deployment facts, not independently inspected in Render:

| Service | Root | Command | Trigger |
| --- | --- | --- | --- |
| Newsletter cron | `backend` | `python -m app.services.newsletter` | `0 13,14 * * 1`, auto-deploy On Commit |
| Maintenance worker | `backend` | `python -m app.workers.maintenance_refresh` | Continuous, auto-deploy On Commit |

The user confirms that the report refresh migration was addressed. The current
Render commit, paid/free web status, tier, process count, effective environment,
cron logs, RAM, runtime, invoice, account creation volume, database size and
external flow configuration remain **unverified**. Therefore an enabled source
default is not proof that that setting is enabled in production.

### Source evidence index

Every finding and comparison references these exact source locations. Line numbers
refer to the reviewed commit, not an inferred deployed artifact.

| Key | Source paths and lines |
| --- | --- |
| N1 | `backend/app/services/newsletter.py:147` CLI, `:132` scheduler; `README.md:981` scheduler purpose, `:1001` explicit DST cron rationale |
| N2 | `backend/app/services/newsletter.py:20` Eastern schedule, `:76` capture due check, `:91` scheduler preflight |
| N3 | `backend/app/services/newsletter.py:52` Dynamics request; `:30` saved reads; `:41` insert |
| N4 | `backend/app/services/newsletter.py:100` monthly aggregation; `:112` saved metrics; `backend/app/services/report_refresh_registry.py:128` collector |
| W1 | `backend/app/workers/maintenance_refresh.py:197` worker/once lifecycle; `:245` CLI; `:186` initialization; `:160` shutdown |
| W2 | `backend/app/workers/maintenance_refresh.py:56` persisted due plan; `:81` bounded sequential cycle; `:31` worker configuration |
| O1 | `backend/app/services/maintenance_observations.py:33` limits; `:136` advisory locks; `:163` state; `:190` failure handling |
| O2 | `backend/app/services/maintenance_observations.py:211` retention/interval; `:246` page/checkpoint transaction; `:274` discovery |
| O3 | `backend/app/services/maintenance_observations.py:310` total snapshot; `:315` total refresh; `:349` day upsert; `:357` due days; `:375` count refresh |
| O4 | `backend/app/services/maintenance_observations.py:410` stale count reads; `:446` observations/grace; `:104` bounded DB transaction; `:112` cancellation drain |
| Q1 | `backend/app/services/maintenance_dynamics.py:68` client/auth; `:100` GET; `:119` pages; `:136` total; `:149` count aggregate; `:165` bisection |
| Q2 | `backend/app/services/maintenance_data_health.py:24` aggregate fields; `:66` splitting; `:86` collection; `:107` snapshot; `:115` refresh; `:143` stale status; `backend/app/services/account_sector_summary.py:15` four query slots/oldest date |
| H1 | `backend/app/services/maintenance_home.py:55` receipt joins; `:74` saved-version invalidation; `:129` Home; `:143` fresh coverage; `:202` freshness metadata |
| H2 | `backend/app/routes/maintenance.py:48` Home/manual-total fallback; `frontend/src/components/MaintenanceHome.js:45` warnings, `:111` focus/coverage polling, `:153` values, `:186` health chart |
| R1 | `backend/app/services/report_refresh.py:78` monitor; `:109` process; `:135` submit; `backend/app/services/report_refresh_store.py:21` scope, `:65` claim, `:115` fence, `:122` completion |
| R2 | `backend/app/services/report_refresh_registry.py:14` newsletter 3,600-second TTL; `:128` newsletter capture; `backend/app/workers/report_refresh.py:10` independent watchdog |
| C1 | `backend/app/background_processing.py:12` switches; `:17` schedules; `:36` profiles/veto; `:77` cadence validation |
| C2 | `backend/app/refresh_limits.py:19` validated budgets; `:53` remaining time; `:117` context-aware HTTP limits |
| C3 | `frontend/src/backgroundProcessing.js:7` build settings, `:24` backend policy; `frontend/src/reportRequests.js:23` request, `:38` explicit polling |
| D1 | `backend/app/database.py:102` broad initializer; `:153` auth schema; `:195` software UPDATE; `:328` guarded constraint change; `:416` newsletter legacy table; `:429` baseline; `:448` legacy-history copy; `:652` commit |
| F1 | `backend/app/routes/marketing.py:35` authorized managed newsletter endpoint; `frontend/src/components/NewsletterSubscribers.js:11` chart; `frontend/src/components/MarketingMetrics.js:632` integration; `frontend/src/components/AccountDataHealthChart.js:19` health rendering |
| A1 | `backend/app/main.py:39` lifespan/schema/policy; `:57` newsletter only; `backend/app/routes/accounts.py:521` independent machine enrichment and veto |
| T1 | `backend/app/services/test_newsletter.py:31` DST tests, `:40` before-nine check, `:50` repeats; `backend/app/workers/test_maintenance_refresh.py:287` once, `:294` busy/incomplete, `:400` persisted optimized cadences, `:422` checkpoint recovery |

### Verified public billing references

- **P1:** [Render pricing](https://render.com/pricing): smallest listed worker
  $7/month; 2-GB worker $25/month; corresponding cron rates $0.00016 and
  $0.00058 per active minute; PostgreSQL storage $0.30/GB. Rates were available
  in Render's indexed pricing table; the dynamic page's extracted body did not
  render the compute table. These are public list rates, not the account's bill.
- **P2:** [Render cron documentation](https://render.com/docs/cronjobs): UTC
  schedules, per-second runtime billing, **$1 monthly minimum per cron service**,
  delayed scheduled overlap, manual-run cancellation and 12-hour platform limit.
- **P3:** [Render billing FAQ](https://render.com/docs/faq) and
  [build pipeline](https://render.com/docs/build-pipeline): provisioned resources,
  workspace/pipeline/bandwidth billing and separately billed build activity.
- **P4:** [PostgreSQL storage documentation](https://render.com/docs/postgresql-creating-connecting):
  storage allocation can grow but cannot be reduced on the existing database.
- **P5:** [Render monorepo support](https://render.com/docs/monorepo-support):
  root-relative commands and root/build-filter-based automatic deploy selection.
- **P6:** [How Render handles scheduled tasks](https://render.com/articles/how-render-handles-scheduled-tasks):
  independent ephemeral compute, active-runtime billing and the monthly cron floor.
  The cost tables below are our calculations from the published rates.

## Newsletter cron: complete execution trace

### Invocation, state and external dependencies

`python -m app.services.newsletter` does the following; it does **not** send a
newsletter, synchronize subscribers individually, enumerate contacts or enrich
Accounts. It observes the current subscriber count of one existing Dynamics
marketing segment. [N1, N3]

1. Import policy/database/auth helpers. Auth loads root/backend dotenv files;
   existing process environment wins. Parse only `--manual`. Without that option,
   effective `NEWSLETTER_SCHEDULER_ENABLED=false` exits zero before initialization.
   The global false switch also vetoes newsletter work. A recurring cron should
   **not** use `--manual` to bypass policy. [N1, C1,
   `backend/app/services/auth.py:11`]
2. Run `initialize_database()`: the broad initializer, not just the recent additive
   report migration. It can create/alter tables and seed/copy legacy data; on an
   established database it still executes initialization SQL. [D1]
3. Construct a local trusted admin principal, organization from
   `CAMOIN360_ORGANIZATION_ID` (default `1`), and submit `newsletter` with
   `scheduled=True`. The CLI is trusted process execution, not an unauthenticated
   public API. [N1, R1]
4. Claim through `report_refresh_state`. Same organization, normalized Dynamics
   identity, report type and parameters identify the same execution. An active
   execution, fresh successful result, automatic failure backoff, or global
   capacity can prevent a new child. Defaults: one-hour newsletter success TTL,
   300-second failure backoff, two active generic executions globally. [R1, R2, C2]
5. An owned claim starts a finite spawned report process; parent waits for its
   tracked tasks. The child checks `capture_if_due()` before provider work. It
   targets the current week's Monday 09:00 America/New_York; before that instant,
   or when any observation was already captured at/after it, capture is a no-op.
   [N1, N2, R2]
6. If due, authenticate with Microsoft Entra's tenant OAuth token endpoint, then
   issue one Dynamics GET to `/msdynmkt_segments`, filtered by
   `msdynmkt_sourcesegmentuid` for segment
   `32d99679-2af5-ef11-be20-7c1e520d6c2f`. It selects only member count and display
   name, requiring exactly one result and a nonnegative integer count. Zero is
   valid; absent/error results are not saved as zero. [N3,
   `backend/app/services/auth.py:74`]
7. Insert an observation keyed by segment and scheduled Monday date, with actual
   UTC capture timestamp and segment name/count. Conflict does nothing. Read saved
   observations and publish the monthly payload to the owned report state. The
   collector suppresses a second read-triggered capture. [N3, N4, R1]
8. Child success/failure is persisted, leases end or expire, and the CLI prints
   that execution finished. The CLI does not explicitly inspect the terminal
   result and turn provider failure/busy into a nonzero process code. [N1, R1]

Successful due capture normally needs **one OAuth POST + one Dynamics GET** in a
fresh child. No due observation normally means zero provider requests. A skipped
claim means no child/provider sequence. Retries/failures, credential identity and
competing processes affect actual counts. These are request counts, not a
verified Microsoft licensing/billing-credit formula. [N2, N3, R1]

### What is stored and who consumes it

| Data/table | Reads/writes and purpose | Consumer/evidence |
| --- | --- | --- |
| `newsletter_subscriber_observations` | Read all observations for this segment; insert weekly count/name/actual time; no overwrite on duplicate key | Newsletter monthly chart [N3, N4, F1] |
| `newsletter_subscriber_snapshots` | Legacy monthly table created/seeded/read into observations by initializer; not the live capture destination | Historical/baseline preservation [D1] |
| `report_refresh_state` | Claim UUID, deadlines/lease, progress, final state, last successful monthly JSON payload | Authorized refresh/status and frontend [R1, R2, F1] |
| Other business/auth/schema tables | Initialization DDL; four named software record UPDATEs; conditional seed/migration SQL | Startup overhead, not subscriber tracking requirements [D1] |

The stored data is an aggregate subscriber count, not subscriber identities or
email addresses. The UI takes the **latest actual observation within each Eastern
calendar month**; it never sums weekly counts. Marketing Metrics renders
`NewsletterSubscribers`, which uses the managed endpoint and reporting-period
filters and offers explicit Refresh. [N4, F1]

### Dual Monday schedule and DST

| UTC execution | Eastern daylight time | Eastern standard time |
| --- | --- | --- |
| Monday 13:00 | Monday 09:00, due | Monday 08:00, before due |
| Monday 14:00 | Monday 10:00, already due | Monday 09:00, due |

The purpose is explicitly documented in `README.md:1001`: the two UTC checks
cover 9 a.m. Eastern under both offsets. Source code uses New York time and tests
both offsets. However, the README's claim that the early winter check is simply
skipped predates the generic successful-refresh TTL interaction below; a no-op
can now still update generic freshness. The production setting itself remains
user-supplied, not inspected through Render. [N1, N2, T1]

**Both times are not necessary for a weekly observation.** If an independent cron
is retained and one-hour summer lateness is acceptable, `0 14 * * 1` is the
simplest code-free alternative: 09:00 winter, 10:00 summer, always after eligibility.
If exact 09:00 local timing is mandatory, a timezone/due-aware dispatch adjustment
is needed; do not claim a UTC schedule plus existing no-op TTL is exact. [N2, R2]

**F-N1: current winter scheduling has a freshness-TTL trap.** Example, derived
from the code and reproduced with a fully mocked claim transaction, not
production timing:

- A 13:00 winter job completes a no-op at 13:00:05 UTC and records generic success.
- The 14:00 job claims at 14:00:02. Last success is only **3,597 seconds** old.
- The one-hour TTL treats that no-op as fresh and suppresses the due capture.
- If this relative timing repeats and no other owner runs later, both Monday
  invocations can finish without a new weekly observation. Different startup
  timing might allow the second run: this is a risk, not proof it happened live.

Evidence: `capture_if_due` returns false before nine [N2]; the registry still
returns a successful saved payload [R2]; `claim` suppresses any successful result
under 3,600 seconds [R1]; worker completion timestamps successful no-ops too
[`backend/app/workers/report_refresh.py:57`]. A near-boundary page-triggered no-op
can also postpone a web-scheduler capture until a later check.

Do **not** remove the backend scheduler while retaining this dual cron and assume
coverage is guaranteed. A separately approved future fix could avoid claiming
before due, distinguish capture success from report-read freshness, and propagate
terminal failure in the CLI. No such fix was implemented during this audit.

### Duplication with FastAPI

After startup schema/auth checks, FastAPI starts one `run_snapshot_scheduler()`
task **per web process** when the newsletter flag is effectively enabled. The
scheduler first checks saved observations; when due it submits the same owned
`newsletter` report. Its sleep is the smaller of one hour and time until next
Monday target. It also checks at startup, so it can recover a due observation
without visitors. It does not run the maintenance worker. [A1, N1, N2]

Under matching database/schema, organization and Dynamics identity, the web timer,
Render cron and managed page/manual requests share the same active claim; an
already saved weekly observation independently suppresses later source requests.
Two cron times do not normally mean two Dynamics GETs. They still create extra
process/init/claim work and a separate cron billing floor. Source identity
normalizes supported tenant/client aliases and excludes unrelated integration
settings. [R1, N2]

Deduplication is not an unconditional exactly-once provider guarantee: differing
organization/credentials/schema, a capture interrupted between provider response
and insert, or stale/abandoned ownership recovery can repeat reads. The observation
unique key prevents duplicate rows, not all duplicate network reads. [N3, R1]

### Suspend/delete and missed-run recovery

| Change | Result |
| --- | --- |
| Remove cron, keep healthy always-on backend scheduler enabled | Weekly capture/catch-up continues without users. Saves the separate cron service charge; modest extra work stays in the already allocated backend. [A1, N1] |
| Keep cron, disable backend newsletter flag | Scheduled CLI still works if its own flag/global are true. Web manual refresh and saved reads remain, but automatic page catch-up is also disabled and UI labels automatic updates disabled/next time absent even though an external cron exists. [F1, `backend/app/services/report_refresh.py:221`] |
| Disable both automatic owners | Saved chart/history remains; no new automatic observations. Authorized manual Refresh can check the current due observation. [C1, N4, F1] |
| Delete cron definition | No PostgreSQL cleanup/deletion is performed by that action; preserve its recorded configuration for rollback. Prior monthly/weekly rows stay. [N3] |

Catch-up collects the **current count for the current eligible week**, at the
actual recovery time. It cannot reconstruct every missed week's or month's
historical count. A backend restart after the current Monday target can capture
on startup; if recovery is before Monday 09:00, it does not backfill the prior
week merely because it was missed. A weekly cron has no source-code retry loop
after it exits; its next scheduled opportunity is the following Monday. Automatic
Render failure retries beyond the documented next schedule were not assumed.
[N2, N1]

**F-N2: monitor the data, not just the cron green badge.** Many provider failures
are stored in `report_refresh_state` while the parent CLI exits zero. A disabled
policy, busy claim or fresh TTL can also exit zero without capture. Launch/DB
exceptions can still exit nonzero. Use the current week's observation and terminal
refresh state to alert; the existing scheduler provides later checks, not a
promise of immediate recovery. [N1, R1]

## Maintenance worker: complete execution trace

### Lifecycle and processing boundaries

1. Import narrow maintenance/auth/database modules. Importing the worker starts
   no web server, newsletter timer, Seamless call or synchronization. Parse
   `--once` and optional operator-only `--manual`. Validate cadence/page/retention
   configuration; invalid CLI configuration returns `2`. [W1, O1, T1]
2. A false global switch exits `0` before initialization unless this is an explicit
   `--manual --once` invocation. The ordinary scheduled command should not include
   `--manual`. The worker's enable switch is the **global** control, not newsletter,
   enrichment or automatic cache-refresh switches. [W1, C1]
3. Install SIGTERM/SIGINT handling and initialize the business database once per
   worker process, with connect timeout 2s, statement timeout 5s and lock timeout
   1s. A persistent worker reuses that initialized process; each cron starts anew.
   [W1, D1]
4. Obtain the cycle advisory lock `(66360,4)`. Read persisted sync states, total,
   daily rows and Data Health snapshot to choose due work. Read a Home version
   fingerprint. No in-memory last-run timestamp is authoritative. [W2, O1, H1]
5. Execute due tasks sequentially: discovery, total, counts/reconciliation, then
   Data Health. Each component receives a fresh shared execution/HTTP/request
   budget; Data Health has an additional narrower collection deadline. A lost
   persistence result stops subsequent remote work; other ordinary task failures
   can leave independent tasks able to succeed. [W2, C2]
6. Re-read saved version and log invalidation if changed. Home web processes
   inspect the durable version on reads; there is no cross-host in-memory cache
   invalidation message requirement. [W2, H1]
7. `--once` returns `0` for overall idle/busy and `1` for error/incomplete.
   Continuous mode instead **sleeps after each cycle**, default 60s, or explicit
   300s, then rechecks. Actual cycle spacing is work duration plus sleep, not
   exactly 60/300 seconds. [W1]
8. Shutdown allows up to 15s drain, then cancels in-flight work. SQL threads are
   drained, failed/incomplete states recorded where persistence works, and
   advisory sessions closed. Cursor/page checkpoints survive. [W1, O1, O4]

**Maintenance is read-only in Dynamics, not read-only in PostgreSQL.** All remote
maintenance requests are OAuth token POST plus Dynamics GETs. There is no
Dynamics PATCH/DELETE, enrichment dispatch, Seamless usage, QuickBooks, Harvest,
GA4, Search Console or email send in these four tasks. Reading stored Data Health
fields does not recalculate/write individual Account health scores. [Q1, Q2]

### Task, frequency, impact and necessity table

Frequencies are effective **unset environment defaults** in the two enabled
profiles. The actual deployed environment was not read. A scheduler only checks
whether work is due; failed/incomplete work can be retried sooner than the
successful-refresh interval. [C1, W2]

| Task | Business purpose / frontend | Production default → optimized | Dynamics impact per due attempt | PostgreSQL impact | Need continuous process? / disabling consequence |
| --- | --- | --- | --- | --- | --- |
| Cycle/due checks | Decide whether saved data needs work; Home version signal | Sleep 60s in both profiles; **300s only if explicitly set** | None for skipped tasks | Cycle advisory session; state/snapshot/version reads | No. Slower checks delay eligible work; sleeping less does not change allocated hosting price. [W1, W2, H1] |
| Account discovery | Recent/attention Accounts, receipt matching, observed-account success-rate coverage in Sophie Home | 120s → 900s | Filtered created-date GET pages, 500 rows/page, at most 10 pages/run; validates next links; overlap can reread rows | `maintenance_account_observations` upserts; discovery interval/cursor/watermark/state writes; retention DELETE | No. Pausing stops new observations and coverage proof; does not stop external enrichment. Freshness/attention conclusions become limited. [O1, O2, Q1, H1] |
| Today's creation count | Home today/week KPI and daily chart | 180s → 3,600s | At least one server-side count for an eligible day; recursive interval splitting if needed; shared 64 count-query budget | Daily upserts and counts sync begin/finish; saved prior days reused | No. Pausing leaves today/week stale/unknown, not a live count. [O3, O4, Q1, H1] |
| Midnight completion / missing-day recovery | Finalize yesterday; fill missing/incomplete dates in last 14 days | Checked each cycle, independently of today's TTL | Count each due missing/incomplete day | One upsert per successful day; earlier successes retained on later failure | No. Runs at next invocation after midnight; outages beyond 14 days do not automatically rebuild all older dates. [W2, O3] |
| Completed-day reconciliation | Correct recent completed counts after upstream changes | 21,600s → 86,400s eligibility per saved row, **two recent completed days** | Up to two extra day counts in simple healthy cases; splits consume same shared 64 budget | Rewrites those eligible daily rows, updates counts state | No. Less frequency delays corrections; changes older than two days are not guaranteed to be reconciled by normal runs. [W2, O3] |
| Total Account snapshot | Home total Account KPI, independent of discovery coverage | 3,600s → 86,400s | One `RetrieveTotalRecordCount(EntityNames=@p1)` GET | One-row total snapshot upsert and total sync state | No. Cached total survives; missing-total Home fallback/manual refresh can still query it through the web. This does not refresh all other maintenance data. [O3, Q1, H2] |
| Data Health aggregate | Average score, Good/Excellent/Needs Enrichment KPIs and distribution chart | 1,800s → 86,400s | Oldest-created timestamp GET + grouped FetchXML over stored `cr73c_datahealthscore`/`cr73c_datahealth`; recursively splits; max 256 reads, four query slots | Replace one snapshot only after complete valid aggregate; health sync state | No. Pausing makes saved health stale; no Account scoring/enrichment functionality is switched off. [Q2, H1, H2] |
| Retention / row limits | Bound observation mirror and scope recent monitoring | During each valid discovery page preparation; default 30 days, max 50,000 rows | No extra provider query for pruning | DELETE older observations; SELECT existing IDs/count; reject row overflow | No. Pausing stops cleanup but Home still filters its reporting window. Resuming validates the pending interval and may refuse a retention gap. It never prunes enrichment history here. [O2, H1] |
| Checkpoint/error state | Reliable recovery, freshness and operational diagnostics | Each actual task/page; no success checkpoint rewrite for a skipped due task | No independent provider work | `maintenance_sync_state` has discovery/total/counts/health rows; page + cursor/watermark commit together; error/incomplete status | No. PostgreSQL persists across processes, but a later run must occur to recover. [O1, O2, W2] |
| Process initialization | Existing business schema/baseline readiness | Once per persistent process; **every cron invocation** | None | DDL/conditional seeds/history copy, and four named software UPDATEs | Not needed repeatedly for synchronization itself; current command nevertheless runs it. Requires cutover review. [D1, W1] |

### Expected durations: bounds, not production measurements

Actual duration depends on pages, SQL latency, aggregate splits and upstream
latency; no live duration was measured. A no-due cycle needs only initialization
(on cron) and local database work. A small ordinary due cycle may take seconds;
a large aggregate or backlog can take minutes. Those are scenarios, not observed
Camoin360 timings. [W2, O2, Q2]

Default execution bounds: 15s per external HTTP request (tightened by remaining
time), 300s **per maintenance component**, global request budget 512 per component
in addition to narrower task budgets, and 120s for Data Health collection.
Three 300s components plus 120s health yields a conservative **17 minutes of task
budgets**, plus startup, saved-state reads and bounded cancellation/SQL cleanup.
It is **not** a single five-minute process deadline. A 600s configured component
budget permits still longer cycles. Startup's 5s SQL timeout is per statement,
not one total initialization deadline. [W2, W1, C2, Q2]

Maintenance SQL helpers set 2s statement and 1s lock limits; cancellation drains
in-flight DB work before releasing locks and permits a short failure-metadata
cleanup budget. The standalone worker does not use the report child's hard
process watchdog: it uses async deadlines/bounded HTTP/SQL. Both lifetime and
failure modes must be included in measured cron runtime. [O4, C2, R2]

## Database and frontend dependency map

| Surface | Required local data | What happens without maintenance | Evidence |
| --- | --- | --- | --- |
| Sophie Home recent/attention table | Observations + latest/first `account_enrichment_history` receipts | Saved rows stay; new Account discoveries stop; missing-request diagnosis becomes unknown when coverage stale | H1, H2, O2 |
| Home enrichment success percentage | Observed current-week Accounts + terminal receipt outcomes and coverage metadata | Known observed outcomes still calculate; coverage-limited indicator remains; no guarantee of whole-week population | H1 |
| Today/week/daily creation chart | `maintenance_account_creation_counts` | Saved/missing/stale values; week total depends on available daily rows | O4, H1 |
| Home total | `maintenance_total_account_snapshot` | Saved value remains; Home refresh/missing fallback may use owned total read when allowed | O3, H2 |
| Home KPI/AccountDataHealthChart | `maintenance_data_health_snapshot`, health sync row | Old aggregate remains, stale after twice health cadence or error; no new per-Account scores are created here | Q2, H2, F1 |
| Newsletter Subscribers within Marketing Metrics | Weekly observations and managed monthly payload | Existing monthly history remains; next observation needs web scheduler, cron or explicit refresh | N4, F1 |
| Management, Company Financials, Productivity, other Marketing reports | Their own request-driven report collectors/caches | Removing maintenance service does not remove those collectors or their PostgreSQL ownership | R1, `backend/app/services/report_refresh_registry.py:76` |
| Account searches, client/software operations, automatic/manual enrichment | Web endpoints, Dynamics and their own credentials/authorization | Continue if backend stays available; automatic enrichment still requires its flags/machine auth | A1 |

The maintenance worker creates/ensures schema for `account_enrichment_history` at
initialization but its scheduled tasks **read/join**, rather than update/delete,
enrichment receipts. Heavy history updates belong to enrichment flows, not this
worker's four task implementations. The worker does not rebuild
`account_data_quality_cache`; that is a separate managed legacy report. Removing
this service alone will not eliminate every database writer or external API
request. [D1, O2, O3, Q2, H1, A1,
`backend/app/services/report_refresh_registry.py:142`]

### Startup side effects that affect cron economics

**F-M1:** `database._initialized` is process-local. Every fresh maintenance/newsletter
CLI calls the broad initializer. It performs schema checks/DDL, baseline newsletter
INSERT-on-conflict and old-observation copy-on-conflict, and the unconditional
four-name software UPDATE at `database.py:195`. Existing users/passwords/integration
credentials are not reset by this startup routine; however it is incorrect to
call it pure schema verification or a no-write no-op. [D1]

If all four named records exist, one invocation can add four row updates even
when values are unchanged. For 30 days, maintenance startup alone can produce:

| Frequency | Initializations/month | Named software UPDATE rows/month, conditional on all four matching |
| --- | --- | --- |
| 15 minutes | 2,880 | 11,520 |
| 30 minutes | 1,440 | 5,760 |
| Hourly | 720 | 2,880 |
| Six-hourly | 120 | 480 |
| Daily | 30 | 120 |

Continuous startup pays this once per restart/deploy instead. Confirm the table's
role/current values and acceptable DDL lock behavior before increasing startup
frequency. A future separately approved cleanup could separate migration/legacy
seed work from ordinary scheduled startup and avoid unchanged UPDATEs; **none
was implemented here**. This caveat helps favor hourly over unnecessary
quarter-hourly cold starts for a near-idle application. [D1, W1]

## Can maintenance safely become a cron job?

### Existing `--once` readiness

**Yes, structurally supported; operational cutover is conditional.** It invokes
one persisted due cycle and exits; it neither waits for all work to become due
nor loops until a large backlog is fully drained. Source tests cover real due
planning, lock skips, nonzero incomplete exits, cursor resume and graceful
interruption; the current audit ran only the safe mocked/in-memory subset listed
at the end, not those PostgreSQL integration tests or production jobs. [W1, T1]

Preserved by the same `run_cycle` execution path:

- Dedicated PostgreSQL cycle and component advisory locks; another service or
  overlapping deployment cannot simultaneously own that component. Connection
  close/process loss releases the session lock. Busy can legitimately exit zero.
- Discovery interval bounds, page cursor, watermark and observation upserts are
  transactional. A page is not marked consumed without its data commit. Incomplete
  work is due again independently of the slower success interval.
- Total/daily/health snapshots retain past successful values on source failure;
  daily counts commit independently, so completed days survive later failure.
- The same external/SQL deadlines, page limits, count split budgets, retention
  checks and Home durable invalidation remain.
- Report refresh ownership still protects web/newsletter child operations. The
  standalone maintenance cycle uses its existing advisory/checkpoint model;
  it **does not** turn all four tasks into `report_refresh_state` jobs or consume
  `REFRESH_MAX_CONCURRENT_EXECUTIONS`. The web total path shares its component lock.

[W1, W2, O1–O4, R1, H2]

Render additionally serializes runs of one cron service, delaying a scheduled run
when its predecessor is active. A manual Trigger Run cancels the active run;
therefore do not use it casually to accelerate a backlog. PostgreSQL safeguards
remain necessary across separate cron services, web/manual paths and deployment
instances. Render's 12-hour stop is an outer platform limit, not the intended
application duration. [P2, O1]

### Frequency evaluation

This table assumes optimized task cadences **900 / 3,600 / 86,400 seconds** for
discovery/today/total-health-reconciliation, successful complete intervals, no
bootstrap and no manual traffic. These are nominal models; timestamps, job
latency, DST midnight work and due-boundary jitter change exact counts. The final
hourly recommendation overrides discovery to 3,600s on both web and cron to match
its accepted monitoring window. [C1, W2]

| Cron | Runs/day; 30-day month | Expected ordinary freshness / approximate healthy work | Tradeoff and recommendation |
| --- | --- | --- | --- |
| `*/15 * * * *` | 96; 2,880 | Discovery around 15m; today around 1h; total/health/reconcile around daily. Nominal discovery 96/day, today 24, total/health 1, completed-day reconciliation about 2 day counts/day | Best alternative for an operational Sophie view. Highest cold-start/DB-init/OAuth frequency; cannot guarantee <15m under jitter/backlogs. |
| `*/30 * * * *` | 48; 1,440 | Discovery around 30m; today around 1h; daily components unchanged. Nominal discovery 48/day | Reasonable compromise; 900s discovery freshness flags become stale for part of each interval unless adjusted consistently to 1,800s. |
| `0 * * * *` | 24; 720 | Discovery/today around 1h; daily components unchanged. Nominal discovery 24/day | Recommended for present near-idle/testing use if hourly diagnostics are accepted. Set discovery freshness to 3,600s; faster missing-request alerts are lost. |
| `0 */6 * * *` | 4; 120 | Discovery/today up to ~6h between opportunities; total/health/reconciliation about daily | Only for occasional status reporting. Current discovery/today max settings are 3,600s, so stale warnings are expected. Slow bootstrap/retry and next-day finalization. |
| `0 6 * * *` | 1; 30 | Discovery/today roughly daily; captures only an early slice of the current Eastern day and stale for most of it; total/health daily | Poor fit for live today/week/recent-account monitoring. Suitable only if those surfaces are intentionally treated as yesterday/daily snapshots and limitations accepted. |

A safe freshness allowance is roughly **configured success eligibility + scheduling
interval + work/dispatch delay**, not a hard exact bound at the nominal TTL.
For example hourly due work can skip one near-boundary run when this start is a
few seconds earlier than the prior cold start; it may then update at the next
hour. Missing runs/backlogs/outages add more. Source timestamps, not just cron
start/end times, must drive alarms. [W2, O2, O3]

Keeping discovery at 900s with an hourly cron does not make its data 15-minute
fresh. Increasing the cadence beyond the valid 3,600s maximum to hide stale
warnings is not supported. Home stops treating stale coverage as proof of missing
Sophie requests; that is a safety safeguard, not a broken synchronization loop.
[H1, C1]

### API and database workload model

Let `D` be actual discovery attempts/day, `p` average pages/attempt (1–10 in a
successful bounded default attempt), `C` count queries/day including splits and
midnight finalization, `T` total GETs/day, and `H` health query count per collection.
Then maintenance data reads are approximately **D×p + C + T + health_attempts×H**.
OAuth POSTs are additional. A healthy nonempty unsplit health collection has an
oldest-date GET and one grouped aggregate (`H=2`); a large tenant may need many
more, or hit its 256-request/120s cap. No live `p`, `C` or `H` was measured. [Q1, Q2]

The stable-count illustrative baseline under optimized success schedules is:

| Schedule | Discovery data reads/day if one page | Today's count/day | Reconcile completed days/day | Total/day | Health/day | Approximate maintenance OAuth/day |
| --- | --- | --- | --- | --- | --- | --- |
| Continuous, explicit 300s sleep | About 96 | About 24 | About 2, plus next-day finalization | 1 | H | About 24 with one-hour token reuse, not guaranteed |
| 15m cron | About 96 | About 24 | Same | 1 | H | Up to roughly 96 when every fresh process needs a token |
| 30m cron | About 48 | About 24 | Same | 1 | H | Roughly 48 under that scenario |
| Hourly cron | About 24 | About 24 | Same | 1 | H | Roughly 24 under that scenario |
| Six-hourly cron | About 4 | About 4 | Same daily correction intent | 1 | H | Roughly 4 under that scenario |
| Daily cron | About 1 | About 1 | Last two completed days plus missing/incomplete recovery | 1 | H | Roughly 1 under that scenario |

These assume work is due on the listed run. The token cache is process-local with
expiry skew, so cron restarts can **increase OAuth calls** even if discovery data
requests are unchanged; short no-due runs authenticate zero times. Count bisection
and health failures dominate worst cases. Daily health success interval does not
mean daily failure interval: error/running health has a five-minute cooldown, and
can be tried again on later cycles. Other incomplete tasks are immediately due
at the next scheduler opportunity. No fixed monthly provider-credit saving is
claimed. [W2, `backend/app/services/auth.py:46`, `:74`]

Maintenance database activity comprises: process-start initialization; a cycle
lock/due-plan/version read set; task state begin/finish only for eligible work;
per-page observation/checkpoint commits; per-day count commits; one-row snapshot
replacements; and retention DELETEs. It does not write a periodic checkpoint while
sleeping. A cron reduces idle due checks, but repeated initialization can add
unrelated writes. In a simple successful attempt, discovery has roughly
2 + 2×pages + 1 helper transactions (ensure/begin, prepare/save each page, finish),
total roughly 5 (snapshot/state/begin/save/finish), counts roughly 4 + due days,
and health roughly 5, plus advisory sessions, due-plan/version reads and startup.
These are code-path estimates, not measured `pg_stat_*` transaction totals. [O1–O4,
Q2, W2, D1]

For calendar context, ideal optimized component opportunities over 30 days are
about 2,880 discovery, 720 today's-count, 30 total, 30 health and 60 reconciliation
day counts, before cold starts/midnights/splits/retries. With hourly scheduling,
nominal discovery opportunities fall to 720. Original production cadences allow
about 720 discovery, 480 today's count, 24 total, 48 health and four reconciliation
rounds per day before scheduling delays; actual deployment settings are unknown.
[C1, W2]

### Backlog, retention and recovery constraints

- A default discovery run reads at most **10×500=5,000 rows/page visits**, including
  overlap and duplicate rows, not necessarily 5,000 new unique Accounts. Nominal
  maximum daily page visits are 480,000 / 240,000 / 120,000 / 20,000 / 5,000 for
  15m / 30m / hourly / 6h / daily. Actual sustainable throughput is lower and the
  retained observation table still has its default **50,000 total-row cap**. [O1, O2]
- A 12,000-row pending interval needs at least three default invocations, before
  overlap/new traffic. Hourly opportunities can take hours; daily opportunities
  can take days. An incomplete prior interval is resumed before full up-to-now
  coverage is declared. Do not call `--once` a full-backlog drain. [O2]
- Discovery bootstrap is 14 days and retention 30 by default. Pending interval
  start/watermark behind the cutoff raises `discovery_retention_gap` rather than
  silently advancing past missing work. Merely rerunning or increasing frequency
  does not fix a row-limit or expired-retention failure. Pruning is transactional
  with interval preparation. [O1, O2]
- Standard worker daily count recovery covers its last **14 reporting days**;
  changing UI to a 30-day chart does not extend this worker's fixed refresh window.
  Source helpers support other bounded day windows, but this CLI has no `--days`
  option. Reconciliation only revisits two recent completed days. Long outages
  need reviewed recovery, not a checkpoint reset. [W2, O3, O4]
- Health splitting is recomputed on another attempt, not a durable per-split queue.
  It publishes only a complete aggregate; a source requiring more than 256 queries
  or 120s can fail repeatedly regardless of cron frequency. Count intervals can
  likewise exhaust 64 reads or be unsplittable around a bulk-import timestamp.
  Old values/unknown indicators are preserved. [Q1, Q2]
- No maintenance function dispatches missing Accounts to Power Automate or
  Seamless. Discovery is monitoring, not the actual Account enrichment delivery
  queue. Preserving the web endpoint and live flows preserves that function. [A1,
  W2, Q1]

## Infrastructure alternatives

Define `B` = existing backend compute, `P` = PostgreSQL compute + allocated storage,
`V` = frontend cost, and `X` = other unchanged workspace/pipeline/network/provider
charges. Let `W` be actual worker compute, `N` newsletter cron bill and `M` a
maintenance cron bill. All totals below are **incremental to B+P+V+X**. The dollar
examples assume a $7 worker, small cron rate, 30 days, and 60s/run; they do not
assert the deployed plan. [P1–P3]

| Option | Required code / Render changes (future approval only) | Cost model; small example | Reliability, freshness, resources / use case |
| --- | --- | --- | --- |
| **A: continuous worker + newsletter cron** | No application changes; retain services, verify optimized flags and explicit 300s sleep | `W+N`; **$8** | Tightest due checks; web/cron newsletter redundancy but TTL/exit-status issues remain. Fixed worker bill even when idle. For actual near-real-time Sophie monitoring/high recovery demand. [W1, W2, N1] |
| **B: continuous worker, no newsletter cron** | No code required; verify always-on backend scheduler, then suspend/remove newsletter cron | `W`; **$7** | Saves about one cron floor, not worker cost. Newsletter depends on web uptime; catches up only an eligible current week. Low-risk first consolidation when backend is reliable. [A1, N1, N2] |
| **C: maintenance cron + newsletter cron** | Existing `--once`; replace worker service with cron; approve init side effects and freshness. Keep newsletter or simplify to Monday 14 UTC. Can keep backend scheduler as fallback; disabling it also changes page automatic metadata | `M+N`; **$2** hourly/60s | Strong process isolation; newsletter independent of web. Slower maintenance/recovery; cold starts/DDL repeat. Best conservative isolated alternative if web uptime is unverified. [W1, D1, H1, N1] |
| **D: one maintenance + newsletter cron** | Shell composition can run both existing commands, but robust result checking, due-only newsletter dispatch and shared initialization would benefit from a separately approved wrapper/code change | `max(1, r×combined_minutes)`; **$1** if combined hourly 120s at small rate | One minimum bill but both CLI initializers run; hourly newsletter no-op attempts; coupled release/failure domain and current CLI can hide provider failure. No savings versus recommended maintenance cron + existing web timer at the same floor. Not first choice as-is. [N1, W1, D1, R1] |
| **E: all scheduling in existing backend** | Newsletter already supported; maintenance requires new lifespan/lifecycle orchestration, per-process coordination and resource tests. No existing flag starts a web maintenance loop | `$0 + incremental backend tier/capacity`; **$0 only if tier unchanged** | Web redeploys/outages affect all work. Maintenance not governed by generic report capacity, extra CPU/RAM/locks can hurt APIs. A web tier rise from $7 to $25 would add $18, dwarfing a small cron saving. Not recommended without measured headroom and implementation review. [A1, W2, R1] |
| **Recommended hybrid: hourly maintenance cron + web newsletter only** | Existing code; replace worker with hourly cron, verify web newsletter owner, remove separate newsletter cron after monitoring proves coverage | `M`; **$1** at hourly/60s | Preserves maintenance isolation and drops both continuously paid worker and redundant weekly service. Accept hourly Sophie visibility and web dependence for newsletter; otherwise select C with its extra ~$1 fallback. [W1, N1, H1] |

### Option D composition, for evaluation only

A configuration-only command can ensure newsletter is attempted even when
maintenance returns incomplete; plain `maintenance && newsletter` would skip it
on a maintenance error. **Do not run this during the audit.** A candidate hourly
cron command is:

```bash
bash -c 'maintenance_rc=0; newsletter_rc=0; python -m app.workers.maintenance_refresh --once || maintenance_rc=$?; python -m app.services.newsletter || newsletter_rc=$?; test "$maintenance_rc" -eq 0 && test "$newsletter_rc" -eq 0'
```

This preserves each component's own locks/deadlines and surfaces maintenance's
nonzero result. It does **not** repair newsletter's terminal-status/exit-code gap,
avoid its fresh no-op TTL, merge schema startup, or create an atomic combined
workflow. Inspecting terminal report state/observations is still required. Set
`NEWSLETTER_SCHEDULER_ENABLED=true` on this cron; otherwise its newsletter command
exits disabled. If web newsletter is disabled to create a sole owner, address the
result monitoring and misleading external-schedule UI metadata first. [N1, R1,
W1, D1]

## Monthly hosting cost model

### What actually changes a bill

| Cost class | Effect of this proposal |
| --- | --- |
| Allocated worker/web compute | Sleeping less or doing fewer queries does not reduce an unchanged always-allocated instance's monthly rate. Removing/suspending the worker allocation after approval is the direct saving. [P1, P3] |
| Cron compute | Active runtime, prorated per second, subject to one $1 minimum per cron service/month. Include imports, DB startup, provider waits, shutdown and no-op runs. A $1 minimum is **not $1 per execution**. [P6] |
| PostgreSQL compute | Remains at the provisioned tier until explicitly changed; lower writes alone do not reduce that tier's fixed charge. No database downsizing is recommended here. [P3] |
| PostgreSQL storage | Charged on provisioned allocation; deleting rows/reducing churn does not automatically reduce the allocation or refund its charge. Render cannot shrink the existing allocation. Lower churn can avoid future growth. No storage operation is proposed. [P1, P4] |
| External APIs | Conditional on source volume, splits, failures and independently delivered enrichment. Maintenance/newsletter use Dynamics + OAuth only; Seamless consumption does not fall simply by removing this worker. Contract/API fees are unverified. [Q1, Q2, A1] |
| Pipeline/workspace/network/frontend | Separate charges/allowances remain. Fewer services can reduce eligible backend commit builds; included pipeline use may have no marginal dollar cost. Tax, credits, previews, bandwidth and Vercel billing excluded from examples. [P3, P5] |

Cron formula for list rate `r` dollars/minute, `n` completed scheduled executions,
and mean billable duration `d` seconds:

```text
cron monthly dollars = max(1, n × d / 60 × r)
```

The following are **calculated scenarios**, not measured production runtimes. They
assume each run finishes before the next scheduled opportunity. Delays, manual
runs, deployment gaps or long overlaps change `n`; do not multiply the nominal
count by a runtime that would require more than one simultaneous cron instance.
[P2]

### Smallest listed cron compute: $0.00016/minute

| Frequency | Planned runs / 30 days | Mean 10s | Mean 60s | Mean 5m | Mean 10m |
| --- | --- | --- | --- | --- | --- |
| 15 minutes | 2,880 | $1.00 | $1.00 | $2.30 | $4.61 |
| 30 minutes | 1,440 | $1.00 | $1.00 | $1.15 | $2.30 |
| Hourly | 720 | $1.00 | $1.00 | $1.00 | $1.15 |
| Six-hourly | 120 | $1.00 | $1.00 | $1.00 | $1.00 |
| Daily | 30 | $1.00 | $1.00 | $1.00 | $1.00 |

The monthly floor absorbs about 6,250 active minutes at this rate. For an hourly
cron, mean runtime must exceed about **8m41s** before the bill exceeds $1; for a
15-minute cron, about **2m10s**. Therefore changing hourly to daily may sacrifice
much freshness **without saving any hosting dollars**. [P1, P2; calculations]

### 2-GB listed cron compute: $0.00058/minute

| Frequency | Mean 10s | Mean 60s | Mean 5m | Mean 10m |
| --- | --- | --- | --- | --- |
| 15 minutes | $1.00 | $1.67 | $8.35 | $16.70 |
| 30 minutes | $1.00 | $1.00 | $4.18 | $8.35 |
| Hourly | $1.00 | $1.00 | $2.09 | $4.18 |
| Six-hourly | $1.00 | $1.00 | $1.00 | $1.00 |
| Daily | $1.00 | $1.00 | $1.00 | $1.00 |

Start the replacement cron at the existing worker's RAM class unless measurement
supports a smaller one. A 512-MB plan is a **pricing illustration**, not an OOM
safety certification. [P1; unverified production memory]

### Current newsletter schedule and alternative totals

A 30-day month has four or five Mondays: the supplied schedule starts **8–10**
newsletter processes. At small compute, even ten five-minute runs cost only
$0.008 before the minimum, so their billed service is still $1. Reducing two
Monday times to one generally saves runtime/startup work, not that $1 floor.
Removing the separate service is what can eliminate the floor. No charge
cancellation/proration behavior for a merely paused cron was verified; confirm
billing treatment rather than assuming an exited disabled process removes it.
Savings describe future recurring allocation, not a refund of an already accrued
monthly minimum.
[P1, P2]

At hourly maintenance, mean 60s:

| Assumed continuous worker tier | Current A | Conservative C (two crons) | Recommended hybrid (one cron) | Illustrative hybrid saving |
| --- | --- | --- | --- | --- |
| $7 worker / small cron rate | $8 | $2 | $1 | $7/month |
| $25 worker / 2-GB maintenance cron | $26 | $2 | $1 | $25/month |

At mean ten minutes, the hybrid becomes about $1.15 / $4.18 respectively, saving
about $6.85 / $21.82 against those illustrative baselines. If retained newsletter
cron needs a larger tier, recompute its own runtime/minimum separately. Actual
savings are `actual W + actual removable N − actual replacement M − any added
backend/monitoring/pipeline cost`, not an asserted invoice reduction.

Keep `B+P+V+X` outside those savings. For example a hypothetical unchanged $19 DB
compute plus 10 billable storage GB adds $22/month in both alternatives, not $22
of savings. This is an arithmetic illustration of independent billing, not an
observed Camoin360 database plan or storage allocation. [P1–P4]

## Exact configuration recommendations

### Policy controls introduced by Phase 1

New policy variable names are `BACKGROUND_PROCESSING_PROFILE` and these five
booleans: `BACKGROUND_PROCESSING_ENABLED`, `NEWSLETTER_SCHEDULER_ENABLED`,
`AUTO_CACHE_REFRESH_ENABLED`, `AUTOMATIC_ENRICHMENT_ENABLED`,
`FRONTEND_POLLING_ENABLED`. Accepted profiles: `production`, `optimized`, `testing`
(case/whitespace normalized). Accepted boolean text: `true` / `false`, not
`yes`, `0`, missing credentials or invalid intervals. Unset profile is production;
unset flags are true in production/optimized and false in testing. Explicit
child settings override profile defaults but **cannot bypass global false**.
Explicit authorized manual operations are separately permitted. [C1]

Precedence: process environment wins over dotenv; explicit schedule/flag values
win over the profile's defaults; the global unattended veto still wins over
individual booleans. Setting `optimized` alone leaves the worker loop sleep at
60s. Setting sleep to 300 alone does not opt into optimized successful task
cadences. No actual Render override/environment group was inspected. [C1, W1]

### Recommended target matrix

All proposed service commands run from Root Directory `backend`. Keep existing
production database, schema/search path, organization binding, Dynamics
credentials and auth secrets; **do not replace them with example values**.
The organization default is 1, but confirm the existing
`CAMOIN360_ORGANIZATION_ID`; do not change tenant/org to force deduplication.
[O1, R1, N1]

| Variable | Backend, recommended hybrid | Existing continuous worker if retained as conservative baseline | Replacement hourly maintenance cron | Newsletter cron if retained | Consolidated cron D, evaluation only |
| --- | --- | --- | --- | --- | --- |
| `BACKGROUND_PROCESSING_PROFILE` | `optimized` | `optimized` | `optimized` | `optimized` | `optimized` |
| `BACKGROUND_PROCESSING_ENABLED` | `true` | `true` | `true` | `true` | `true` |
| `NEWSLETTER_SCHEDULER_ENABLED` | `true` | `false` | `false` | `true` | `true` |
| `AUTO_CACHE_REFRESH_ENABLED` | `true` | `false` | `false` | `false` | `false` |
| `AUTOMATIC_ENRICHMENT_ENABLED` | **`true`** | `false` | `false` | `false` | `false` |
| `FRONTEND_POLLING_ENABLED` | `false` | `false` | `false` | `false` | `false` |
| `MAINTENANCE_REFRESH_INTERVAL_SECONDS` | `300` (not a web loop) | **`300`** | `300` (validated, not slept in once) | Not consumed | `300` (once) |
| `MAINTENANCE_DISCOVERY_SECONDS` | **`3600`** for hourly target | `900` | **`3600`** | Not consumed | `3600` for hourly |
| `MAINTENANCE_TODAY_SECONDS` | `3600` | `3600` | `3600` | Not consumed | `3600` |
| `MAINTENANCE_TOTAL_SECONDS` | `86400` | `86400` | `86400` | Not needed for newsletter | `86400` |
| `MAINTENANCE_RECONCILE_SECONDS` | `86400` | `86400` | `86400` | Not consumed | `86400` |
| `MAINTENANCE_DATA_HEALTH_SECONDS` | `86400` | `86400` | `86400` | Not consumed | `86400` |

The retained-worker column is an **alternative**: pair backend discovery with
that worker's `900`, not the hourly target's `3600`. For a 15-minute cron, use
`MAINTENANCE_DISCOVERY_SECONDS=900` on both backend and cron; for 30 minutes use
`1800`. The remaining optimized cadences can stay as above. For 6h/daily, no
current setting can make discovery/today legitimately fresh throughout the whole
interval; do not exceed their validation bounds. [C1, O1, H1]

`optimized` is recommended for clear defaults, not a magic requirement: explicit
validated equivalent cadences under production yield the same due plan.
`MAINTENANCE_REFRESH_INTERVAL_SECONDS=300` is useful for a retained continuous
worker and a documented fallback, **not what makes a once cron hourly**. The
Render cron expression is the external dispatch frequency. [C1, W1]

Turning unused enrichment/polling flags false on the standalone job does not
turn off the backend's separately configured machine endpoint. Do not share a
single global `BACKGROUND_PROCESSING_ENABLED=false` override across production
services to suppress a worker: it would veto backend automatic enrichment too.
There is no separate web-maintenance-scheduler flag in this implementation.
[A1, C1]

### Commands and service ownership

| Service / alternative | Command | Schedule / deployment |
| --- | --- | --- |
| Backend, keep | `python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT"` (retain actual working start command) | Existing web service; newsletter timer remains enabled |
| Continuous worker, A/B only | `python -m app.workers.maintenance_refresh` | Continuous; explicit 300s sleep |
| Maintenance cron, target | `python -m app.workers.maintenance_refresh --once` | **`0 * * * *`**; main, Root `backend` |
| Faster maintenance alternative | Same once command | `*/15 * * * *` or `*/30 * * * *` |
| Newsletter independent fallback | `python -m app.services.newsletter` | Prefer **`0 14 * * 1`** if 10-a.m. summer capture is acceptable; not the dual-slot assumption |
| Consolidated D candidate | Shell composition above | `0 * * * *`; result monitoring needed |

Use `pip install -r requirements.txt` for the existing native backend build.
Keep On Commit deploys on the selected active services to track main; suspended
rollback definitions should not accidentally resume as active duplicates on a
later change. Root `backend` limits automatic deploy selection to eligible
backend changes, with build filters potentially narrowing it further. An eligible
commit can build multiple services independently; removing a redundant service
can reduce pipeline usage. No measured pipeline dollar saving is asserted. [P3, P5]

The maintenance cron needs the same database/schema and Dynamics identity as the
backend's maintenance reads. Required existing Dynamics settings:
`DYNAMICS_API_URL`, `TENANT_ID` (or `Tenant_ID`), `CLIENT_ID` (or `Application_ID`),
`CLIENT_SECRET` (or `Client_Secret`), `DYNAMICS_SCOPE`. Newsletter uses the same
provider and reviewed organization ID. Preserve the actual values; do not copy
QuickBooks, Harvest, Google or Seamless secrets to a job that does not need them.
Only matching relevant Dynamics identity is needed for shared newsletter scope.
[`backend/app/services/auth.py:14`, Q1, R1]

### Execution limits introduced during blocker remediation

Set consistent valid limits on backend and any active report/newsletter process;
maintenance consumes the HTTP/total/request/DB parts but not the generic report
capacity lease. Recommended initial values below retain defaults except the
small-instance generic report concurrency limit. [C2, R1]

| Variable | Default | Recommended | Valid integer range |
| --- | --- | --- | --- |
| `REFRESH_HTTP_TIMEOUT_SECONDS` | 15 | 15 | 1–30 |
| `REFRESH_TOTAL_TIMEOUT_SECONDS` | 300 | 300 | 15–600 |
| `REFRESH_SYNC_TIMEOUT_SECONDS` | 10 | 10 | 2–10 |
| `REFRESH_MAX_REQUESTS` | 512 | 512 | 1–4,096 |
| `REFRESH_MAX_RETRIES` | 2 | 2 | 0–3 |
| `REFRESH_MAX_RETRY_DELAY_SECONDS` | 10 | 10 | 0–30 |
| `REFRESH_DB_TIMEOUT_MS` | 3000 | 3000 | 100–5,000 |
| `REFRESH_LEASE_GRACE_SECONDS` | 10 | 10 | 10–30 |
| `REFRESH_MAX_CONCURRENT_EXECUTIONS` | 2 | 1 initially if small web instance | 1–8 |
| `REFRESH_FAILURE_BACKOFF_SECONDS` | 300 | 300 | 30–3,600 |
| `REFRESH_MAX_PAYLOAD_BYTES` | 16777216 | 16777216 | 1,024–33,554,432 |

The retry controls chiefly bound report-provider retries (not a new maintenance
retry engine). Maintenance's next attempt is its next invocation and its own
page/count/health budgets remain. `REFRESH_FAILURE_BACKOFF_SECONDS` belongs to
owned generic report claims; it is not an additional global maintenance delay.
[C2, W1, W2, R1]

### Existing maintenance safeguards: retain, do not use as disable switches

| Variable | Default / recommendation | Bounds or role |
| --- | --- | --- |
| `MAINTENANCE_BOOTSTRAP_DAYS` | 14 | 1–30 |
| `MAINTENANCE_RETENTION_DAYS` | 30 | 1–90, at least bootstrap |
| `MAINTENANCE_MAX_OBSERVATIONS` | 50000 | 1–500,000 retained rows |
| `MAINTENANCE_PAGE_SIZE` | 500 | 1–5,000 |
| `MAINTENANCE_MAX_DISCOVERY_PAGES` | 10 | 1–100/run |
| `MAINTENANCE_OVERLAP_SECONDS` | 300 | 1–86,400 |
| `MAINTENANCE_MAX_COUNT_REQUESTS` | 64 | 1–256/run |
| `MAINTENANCE_PENDING_GRACE_SECONDS` | 300 | 1–86,400; overdue inference, not poll cadence |
| `MAINTENANCE_PROCESSING_GRACE_SECONDS` | 900 | 60–86,400 in Home; delayed-processing label |

Environment cadence bounds are discovery 60–3,600, today 120–3,600, total
1,800–86,400, reconciliation 3,600–604,800, Data Health 900–86,400 and continuous
loop sleep 60–300 seconds. This is why six-hourly/daily operation cannot be made
to look continuously fresh by setting every interval equal to its cron schedule.
[O1, H1, C1, W1]

### Vercel and configuration conflicts

Recommended optional frontend build alignment:

```text
REACT_APP_BACKGROUND_PROCESSING_PROFILE=optimized
REACT_APP_BACKGROUND_PROCESSING_ENABLED=true
REACT_APP_FRONTEND_POLLING_ENABLED=false
REACT_APP_API_BASE_URL=<retain the existing production backend origin>
```

Backend policy is fetched before dashboards mount; effective automatic polling
requires both frontend and backend permission. Therefore backend
`FRONTEND_POLLING_ENABLED=false` works even before a matching frontend rebuild,
after policy reload. Explicit manual refresh still uses bounded status polling
in all profiles. Suppressing page polling reduces utilization, not the price of
an unchanged provisioned service. [C3, H2]

Conflicts/redundancies to check, without exposing secrets:

- Actual Render service values vs linked environment-group overrides; do not
  assume the source default or profile overrides an explicitly set old interval.
- Global false + enrichment true still means enrichment disabled. Keep the web
  global and enrichment flags true. Testing profile defaults all unattended work
  off; do not apply it to production machine ingress as a cost shortcut.
- An active Render cron plus web newsletter true is duplicate *eligibility
  checking*, normally deduplicated provider work, but still a redundant service.
- Web newsletter false suppresses its scheduler **and** automatic read catch-up
  and automatic-update UI metadata; there is no independent timer-only switch.
- Continuous/once maintenance does not consume newsletter/cache/enrichment/polling
  switches as task selectors; setting them false alone does not stop maintenance.
- The 300s sleep is irrelevant to the timing of `--once`; a disabled continuous
  worker that exits and gets restarted is not an infrastructure saving.
- Alias credentials should resolve to the same principal; do not use missing
  credentials, invalid integers, enormous sleeps or recurring `--manual` bypasses
  as processing controls. [C1–C3, A1, N1, W1, R1]

## Safe implementation and deployment roadmap — not executed

### Priority 0: collect deployment evidence and approve the operating SLA

1. Read actual service tiers, invoice lines, service counts, effective flags and
   cadence overrides, region/schema, backend uptime and actual deployed commit.
   Confirm paid always-on web status before relying on its timer. Do not change
   credentials or live flows. Compare recorded observation timestamps against
   the winter dual-cron risk; source reasoning is not proof of a live miss.
2. Inspect existing logs and PostgreSQL freshness **read-only**: last successful
   discovery/counts/health, pending interval age, page budget hits, row count/oldest
   observation, and current-week newsletter observation. Establish result-based
   alerts, not merely cron exit zero. Do not run production jobs for this audit.
3. Use existing runtime/RAM logs if available; otherwise validate the proposed
   architecture in an isolated synthetic environment before authorizing cutover.
   Require a mean/p95 runtime that fits the intended schedule with headroom, no
   unexplained OOM/restart or growing backlog, and acceptable initialization locks.
4. Review the four software UPDATE rows/DDL/seed side effects and accepted hourly
   Home freshness. If not acceptable, approve a targeted startup cleanup or choose
   an alternative; do not silently deploy around this finding. [D1, W1, H1]

### Priority 1: remove only the proven redundant newsletter service

If the backend is always on, confirm its scheduler is effectively enabled and
recent observations are current, then **after approval** suspend the newsletter
cron for a reversible evaluation. Observe a complete newsletter window and any
restart/catch-up behavior with result alerts. Retain its command/schedule/tier/
environment references for rollback; delete the service only after explicit
acceptance. This can save its service minimum independently of the worker move.
If web uptime is unreliable, keep it and prefer the single 14-UTC fallback slot
pending approved review of exact-time requirements. [N1, N2, P2]

### Priority 2: replace the continuous allocation, preserving the same data

1. Confirm the already-addressed additive report schema and existing auth/business
   schemas; keep startup verification. No new migration is needed for changing
   this service's dispatch architecture. Do not reset or rewrite checkpoints.
2. Prepare the new cron definition with `--once`, same database/schema/region,
   Dynamics identity, reviewed organization, matching web freshness cadences,
   valid budgets and hourly schedule. Use the existing worker's memory class
   initially. Do not activate two unnecessary maintenance owners indefinitely.
3. In an approved cutover window, drain/suspend the continuous worker gracefully,
   then enable the maintenance cron. Advisory locks protect a transient overlap;
   do not rely solely on Render's single-service guarantee across both services.
4. Observe the first normally scheduled run: exit status, duration, source
   query/page counts, persisted cursor progress and snapshots. An incomplete
   bootstrap can legitimately return nonzero and require later scheduled runs.
5. Read Home and saved newsletter data through authorized endpoints; separately
   verify automatic enrichment policy remains true, using existing history/logs
   rather than injecting test deliveries or modifying Power Automate flows.
6. After an agreed observation window with no growing backlog or unacceptable
   stale views, remove the old worker service definition only with approval.
   A persistent process merely exiting disabled is not equivalent to releasing
   its paid service allocation. [W1, W2, O1–O4, A1]

App code and existing generic refresh ownership need no change for the once
command itself. The startup/observability improvements identified here are
separate proposed work, not modifications hidden in this documentation audit.

### Priority 3: tune only where it changes cost or necessary freshness

Measure active runtime against the relevant cron floor before slowing hourly to
six-hourly/daily. If faster Sophie monitoring is needed, use 15/30 minutes with
matched web cadence and measured catch-up capacity. If hourly still costs $1,
daily cannot improve that minimum. Do not reduce PostgreSQL storage, disable
automatic enrichment or implement all-web maintenance to chase unproven savings.
[P1–P4, H1, A1]

### Example read-only evidence queries

These are **provided for a later authorized operator session, not executed here**.
Use the same reviewed production schema/search path. They expose no opaque
Dynamics pagination URL or credential values.

```sql
BEGIN READ ONLY;
SELECT current_database(), current_schema();
SELECT sync_key, status, last_succeeded_at, watermark, interval_start, interval_end,
       requests_last_refresh, rows_last_refresh, last_error
FROM maintenance_sync_state ORDER BY sync_key;
SELECT COUNT(*) AS observed_accounts, MIN(dynamics_created_on) AS oldest_created,
       MAX(dynamics_created_on) AS newest_created
FROM maintenance_account_observations;
SELECT fetched_at, value FROM maintenance_total_account_snapshot;
SELECT reporting_date, value, fetched_at, is_complete
FROM maintenance_account_creation_counts ORDER BY reporting_date DESC LIMIT 14;
SELECT fetched_at, total_accounts, average_score FROM maintenance_data_health_snapshot;
SELECT snapshot_key, subscriber_count, captured_at
FROM newsletter_subscriber_observations ORDER BY captured_at DESC LIMIT 8;
SELECT report_type, organization_id, status, started_at, deadline_at, last_success_at,
       requests_used, error_code
FROM report_refresh_state WHERE report_type IN ('newsletter','maintenance_total');
ROLLBACK;
```

`python -m app.workers.report_refresh_schema` is the existing separate read-only
schema check. It does not run maintenance. Do not substitute
`--once`/`--manual` for a read-only health check: those commands can contact Dynamics
and write PostgreSQL. [W1, `backend/app/workers/report_refresh_schema.py:10`]

## Rollback instructions — future approval required

- Preserve original service definitions and actual environment values before
  any change. Restart/resume the old continuous maintenance command only after
  disabling future replacement-cron scheduling and allowing any active run to
  finish or drain. Existing locks limit transient overlap, but avoid two permanent
  owners. Restore the paired backend freshness settings as well.
- Reenable the separate newsletter cron if web-only coverage proves unreliable.
  Do not blindly restore the dual winter schedule as a guarantee; its TTL issue
  remains. Confirm same source/org and inspect whether the current eligible week
  already has an observation before deciding on any separately authorized manual
  recovery. Capturing today does not reconstruct missing historical weeks.
- Leave all PostgreSQL tables, report payloads, application users, credentials,
  receipts, watermarks/cursors and saved observations in place. No database
  restore, truncate, data deletion, migration reversal or Power Automate change is
  part of this architecture rollback. Keep automatic enrichment enabled on web.
- Reverting the dispatch architecture needs no frontend rollback. Reverting any
  optional polling policy requires a backend setting reload and possibly a new
  Vercel build if build-time values were changed. [O1–O4, R1, C3, N2]

## Remaining risks and validation evidence

**Verified in source:** two newsletter owners; weekly Eastern due semantics and
one-hour no-op TTL interaction; parent CLI result gap; real `--once` mode;
persisted checkpoints and advisory locks; per-component deadlines; startup SQL
side effects; frontend dependencies and manual refresh controls. These do not
prove the corresponding production incident or effective configuration.

**Still unverified:** Render invoices/tier/discounts; backend sleep/uptime/process
count; actual cron runtime and peak RAM; Dynamics row volume/page/aggregate cost;
source latency/quotas; backlog age and 50k cap headroom; actual stale intervals;
weekly observations/duplicates; schema grants/DDL lock contention; alerts;
Power Automate flow retry/processed-state logic; any other scheduled services
outside the supplied definitions. Do not claim they were inspected.

No production jobs or authenticated provider/Render API requests were made.
Existing tests run safely with database URLs disabled and Python external egress
blocked:

```text
backend/app/services/test_newsletter.py
backend/app/workers/test_maintenance_refresh.py::WorkerConfigurationTest
Result: 16 passed, 5 passed subtests (in-memory SQLite and mocked providers)
```

A pure extracted-function calculation confirmed the two UTC/Eastern offsets.
A fully mocked `report_refresh_store.claim` transaction reproduced suppression at
3,597s after generic success, without a PostgreSQL connection. A separate
arithmetic calculation produced the cost tables. These checks performed no
production/provider work. Full
PostgreSQL recovery/concurrency tests and live deployment validation were **not
rerun in this read-only audit**; their existing source coverage is identified in
T1. Documentation/diff validation is performed after creating this report.

**Final service decision:** keep the backend, PostgreSQL and Vercel. Target an
hourly `--once` maintenance cron and release the continuous worker allocation
after the readiness gates. Eliminate the newsletter cron only after proving the
backend's existing scheduler and freshness monitoring can be the owner. If that
cannot be proved, keep a corrected independent newsletter fallback for roughly
one extra cron minimum. Avoid consolidating maintenance into the web backend or
building a new combined scheduler merely to save that small minimum. All service,
configuration and code changes require a separate approved implementation step.
