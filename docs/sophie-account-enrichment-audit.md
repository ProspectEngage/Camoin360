# Sophie Maintenance — Account Enrichment Audit

Date: 2026-12-01. Scope: the current working tree of Camoin360, including the existing, uncommitted infinite-scroll changes in `EnrichmentWorkspace.js`.

## 1. Executive summary

**Verified: Sophie Maintenance → Enrich Accounts uses Seamless.AI for company data. OpenAI is not called by the reachable manual or automatic enrichment implementations.** Descriptions and NAICS codes come from Seamless; matching and normalization are deterministic Python rules. There is no OpenAI fallback for incomplete provider results.

The tab searches Dynamics directly, lets a user select Accounts and one or more of nine fields, and submits one HTTP request containing the whole selection. The backend processes Accounts sequentially, fetches each Account, searches Seamless once or twice, validates returned values, and sends one Dynamics PATCH if at least one selected blank field has a usable value. It sleeps one second after every Account. It does not enqueue a durable job. [F1–F4, B1–B5, S1–S4]

Existing nonblank CRM values are protected by an initial-read check, but **there is no conditional write or second read**. A concurrent CRM edit can therefore be overwritten between the read and PATCH. Company-name similarity is mandatory, but a name-only confidence score of 20 is sufficient; no minimum confidence threshold, ambiguity rejection, or location-conflict veto exists. [B4–B5, S2–S3]

Manual and automatic enrichment share the Seamless adapter and Dynamics HTTP helpers, but differ in policy, validation, credit accounting, and history. Automatic calls use a persistent attempted flag and PostgreSQL attempt history; manual calls ignore that flag, do not set it, and record successful changes only in a short local JSON log. Both use a local JSON weekly usage counter whose increments do not equal actual Seamless HTTP request counts. [B5–B7, H1–H3, U1–U2]

Highest-priority opportunities are safer matching, organization-scoped authorization, durable/idempotent jobs and history, atomic credit accounting, and conditional Dynamics writes. No changes are implemented by this audit.

## 2. Method, evidence, and limits

This is static source inspection only. No application/service code was imported or executed, no tests or workers were run for this audit, no database was queried, and no provider or CRM requests were made. No credentials or environment-file contents were inspected or copied. The only intended filesystem change for this investigation is this report. Existing uncommitted code, telemetry files, and documents are preserved.

“Verified” means the inspected code establishes the behavior. Request volumes are estimates derived from that code under stated assumptions. The audit cannot establish deployed revisions, actual environment-variable values, live provider response schemas or billing rules, current balances, database contents, Dynamics column metadata, Dataverse server-side automation, or the configuration/retry behavior of an external Power Automate flow. Test source is corroborating evidence, not a claim that tests ran during this investigation.

Source references below give repository-relative paths, exact function names, and line ranges. Line numbers describe this working tree and can move with future edits. Reference links point to the relevant source file and starting line.

## 3. Complete workflow

```mermaid
flowchart TD
    UI[landingPage: enrichment view] --> WS[EnrichmentWorkspace]
    WS -->|Search Dynamics / scroll: GET| SEARCH[/accounts/data-quality/search/]
    SEARCH --> FILTER[OData filters + missing-field validation]
    FILTER -->|GET accounts, follow nextLink from start| CRM[(Dynamics 365 Accounts)]
    CRM --> ROWS[25 displayed rows per batch; select loaded Accounts]
    ROWS --> CHOOSE[Choose fields → confirm → run]
    CHOOSE -->|POST account_ids + fields_to_update| RUN[/accounts/enrichment-run/]
    RUN --> AUTH[JWT + main-module authorization]
    AUTH --> LOOP[enrich_selected_accounts: sequential loop]
    LOOP --> READ[enrich_account: metrics + GET current Account]
    READ --> ELIG{Named Account + selected blank fields + budget?}
    ELIG -->|No| RESULT[Per-Account skipped / failed / no-match result]
    ELIG -->|Yes| ADAPTER[enrich_with_seamless]
    ADAPTER -->|POST company name + location, limit 5| SL[Seamless company search]
    SL --> USABLE{Domain or usable phone present?}
    USABLE -->|No: one name-only fallback POST| SL2[Same Seamless endpoint]
    USABLE -->|Yes| MATCH[Name gate + confidence/ranking]
    SL2 --> MATCH
    MATCH --> NORMAL[Map nine logical columns; validate selected fields]
    NORMAL -->|At least one valid selected blank value| PATCH[PATCH Account; no ETag condition]
    PATCH --> CRM
    PATCH --> LOG[Local metrics_tracker.json successful-update log]
    NORMAL -->|No match / no usable selected values| RESULT
    ADAPTER --> USAGE[Local usage_tracker.json + optional balance header]
    LOG --> RESULT
    RESULT --> SLEEP[Sleep 1 second; next Account]
    SLEEP --> LOOP
    LOOP --> RETURN[Return aggregate + individual outcomes]
    RETURN --> REFRESH[Invalidate caches; frontend searches first batch again]

    FLOW[External Power Automate / caller] -->|POST enrich-one/id| AUTO[Machine key or user authentication; background policy]
    AUTO --> HIST[(PostgreSQL automatic attempt history)]
    AUTO --> ONE[enrich_one_account]
    ONE --> GATE[GET Account; attempted flag; credit-worthy missing fields]
    GATE --> ADAPTER
    ONE --> MARK[PATCH missing values + attempted flag + timestamp]
    MARK --> CRM
    ONE --> HIST

    OTHER[Management dashboard AiChatBox] --> CHAT[/ai/chat → OpenAI Responses API/]
```

The diagram's automatic branch shares the adapter, not the manual loop/normalizer. The OpenAI branch is separate and is not connected to Account enrichment.

### 3.1 Frontend initiation and search

1. `frontend/src/landingPage.js:386–387` renders `EnrichmentWorkspace` for `activeView === "enrichment"`. The workspace's field allowlist is at `EnrichmentWorkspace.js:86–90`. [F1–F2]
2. `search()` at lines 193–200 creates an enrichment-mode query: text, country, state, city, sector, Data Health class, missing fields with AND/OR, `page: 0`, and `page_size: 25`. Without an explicit missing-field selection it sets `needs_attention: true`.
3. The query effect at lines 153–180 calls `getCached()` for `/accounts/data-quality/search`. `apiClient.js:12–47` caches identical GETs and shares in-flight requests. Its key consists of URL and parameters, not authentication/organization. Normal logout clears that cache through `auth.js:100–104`; the shared key remains a design limitation if identities change without clearing it. [F2–F3]
4. Infinite scroll at lines 182–191 advances the backend page index, appends/deduplicates displayed rows, and preserves selection. The table scrolls within a 600px container with sticky headers. Select-all means all **loaded** Accounts, not all matching CRM Accounts. The UI stops at page 199. [F2]
5. `search_accounts_data_quality()` builds arguments for `search_accounts_data_quality_from_dynamics()`. This is a direct Dynamics query, not a read of the PostgreSQL Account cache. It applies an OData filter, stable ordering by name and Account ID, then Python missing-field validation. Every new requested page starts reading Dynamics from the beginning; `nextLink` is followed inside that request and is not retained between UI batches. The preferred Dynamics batch is 250; target results are capped at 5,000 and 20 Dynamics reads per enrichment-mode search request. [B1–B2]
6. Search is wrapped in `bounded_read()`: the HTTP backend deadline defaults to 10 seconds, configurable only within 2–10 seconds. Although the workspace passes a 300-second GET timeout, `getReport()` caps individual frontend GETs at 15 seconds. There is no managed refresh/job status for this search. [F3, R1]

### 3.2 Manual enrichment execution

1. `toggle()` selects IDs. The UI reveals selected-Account actions; the user chooses canonical field names and confirms. `run()` posts `{account_ids, fields_to_update}` to `/accounts/enrichment-run` with bearer authorization and a 300,000ms timeout. It is a direct Axios POST, without the report GET cache or a job polling wrapper. [F2]
2. Application middleware requires the `main` module (or admin), validates the user, and sets request state. The route also uses `Depends(require_user)`. `ManualEnrichmentRequest` requires nonempty lists, rejects blank IDs, validates supported fields, and deduplicates **field names**. It does not validate Account IDs as UUIDs, deduplicate Account IDs, or impose a maximum batch size. [A1–A2, B1]
3. `run_enrichment()` awaits `enrich_selected_accounts()`. For each ID, the latter awaits `enrich_account()`, catches unexpected per-Account exceptions, appends the outcome, and sleeps one second, including after the final Account. No task queue, durable checkpoint, batch transaction, or parallel processing is used. [B3, B5]
4. `enrich_account()` increments local processed metrics before reading Dynamics, fetches `MANUAL_ACCOUNT_FIELDS`, rejects a blank company name, and computes eligible fields as requested fields whose current value is null or whitespace-only. Existing values of zero are populated. It checks the weekly budget before calling the provider. Any missing selected field can justify a paid manual lookup, including description or city alone. [B4–B5]
5. It calls the shared Seamless adapter. An exception becomes `failed`; an empty mapping becomes `no_match`. After a successful adapter invocation, including no match, it increments local usage once. If that usage write fails, manual processing stops without a Dynamics PATCH despite having already called the provider. [B5, U1]
6. It normalizes only eligible selected fields. If none produce usable values, it returns `no_updates_needed`. Otherwise it calls `update_account()` once with only those values. A 200 or 204 response confirms success. Transport failures produce `completion_uncertain: true`, since Dynamics may have applied the PATCH before the response was lost. There is no follow-up reconciliation read. [B4–B5]
7. After confirmed success, `log_update()` increments successful-update metrics and appends a local JSON change log. Audit-log failure does not convert the confirmed CRM update to failure. It returns per-Account status, updated field names, and confirmed changes, then the batch returns aggregate counts. [B5, U2]
8. The route invalidates in-memory Account endpoint caches. The frontend shows individual outcomes, invalidates the browser search cache, and forces a search from page zero. This does not update a PostgreSQL Account mirror or initiate a reconciliation job. [B3, F2]

## 4. Definitive provider and OpenAI findings

### 4.1 External provider inventory

| Provider | Reachable operation | Information exchanged | Role / frequency |
| --- | --- | --- | --- |
| Seamless.AI | `POST https://api.seamless.ai/api/client/v1/search/companies` | Company name, city, state, country; up to five candidates returned | Sole enrichment-data provider; 1–2 HTTP searches per eligible lookup |
| Microsoft Dynamics 365 / Dataverse | `GET {DYNAMICS_API_URL}/accounts?...`; `GET /accounts(id)?$select=...`; `PATCH /accounts(id)` | Existing CRM values, search filters, and validated missing-field updates | Account discovery, authoritative read, final write |
| Microsoft Entra ID | `POST https://login.microsoftonline.com/{TENANT_ID}/oauth2/v2.0/token` | Application OAuth client credentials and configured Dynamics scope | Client-credentials token; cached per process, refreshed near expiry |
| PostgreSQL | Psycopg database connections | Authentication records; automatic attempt metadata and Home observations | Infrastructure/storage, not an enrichment data provider |
| OpenAI or configured compatible Responses endpoint | `POST {OPENAI_API_BASE}/responses` | Management dashboard context and chat messages | Separate management chat only; zero requests from either enrichment path |
| Power Automate | Inbound `/accounts/enrich-one/{account_id}` trigger | Account ID, machine authentication or user bearer token | External automatic trigger; no outbound Power Automate request in enrichment code |

References: S1–S4, B2, B4, A3, O1–O2, H1.

No Seamless company-details endpoint, contacts endpoint, separate description API, web scraper, AI classifier, or NAICS lookup service is invoked by these paths. The adapter only consumes selected fields from the company-search response; static inspection cannot assert every field the real service returns.

### 4.2 OpenAI execution-path proof

The manual path is `EnrichmentWorkspace.run → run_enrichment → enrich_selected_accounts → enrich_account → enrich_with_seamless → local normalizers → update_account`. The automatic path is `enrich_one → automatic_enrichment_request → enrich_one_account → enrich_with_seamless → _normalise_enrichment_value → _mark_enrichment_attempted → update_account`. Their auxiliary calls reach local JSON telemetry, PostgreSQL history/authentication, deterministic location helpers, and Entra authentication. None calls the AI route or an AI service. [F2, B3–B7, H1–H3, U1–U2, A3]

Repository application-source searches for OpenAI SDK imports/client initialization, `OPENAI_API_KEY`, Chat Completions, Responses calls, GPT model names, and AI helper use found the direct HTTP integration in `backend/app/routes/ai.py`, with UI callers in `AiChatBox` on `managementDashboard.js`. No OpenAI SDK client is used by the inspected integration, and no Chat Completions call was found. Merely registering both routers in `main.py` does not invoke AI. [O1–O2, A1]

| Requested AI capability | Finding for enrichment |
| --- | --- |
| Company descriptions | Copied from selected Seamless `description`; no generation |
| NAICS classification | Selected Seamless `naicsCode`, validated as 2–6 ASCII digits; no inferred classification |
| Company matching | Name/token comparisons, `SequenceMatcher`, and deterministic scores |
| Validation / cleaning | URL, integer, text, state/province and NAICS rules |
| Incomplete-data fallback | One additional Seamless name-only search in specific circumstances; never OpenAI |
| Model, prompt, inputs, outputs | No enrichment model or prompt; not applicable |
| OpenAI requests per enriched Account | **0**, for both manual and automatic application paths |

**OpenAI elsewhere:** `chat_with_dashboard_context()` uses `OPENAI_API_KEY`, configurable `OPENAI_API_BASE` (default `https://api.openai.com/v1`), and `OPENAI_MODEL` (source default `gpt-5.5`; actual deployed value unverified). On an explicit management chat submission it sends a developer instruction to answer concisely from dashboard context, identify uncertainty, and avoid inventing absent data. Inputs include the section, JSON context truncated to 12,000 characters, and the last ten messages. The route accepts up to twelve messages of up to 4,000 characters each. It sends one Responses request with `max_output_tokens: 700`, extracts text, and returns `{answer, model}`. The code exposes no enrichment tool or Dynamics write to that response. This is one request per chat submission, independent of Account count. [O1–O2]

The zero-OpenAI conclusion applies to reachable repository application code. Seamless's own internal data-processing methods, server-side Dynamics plugins/flows, or external Power Automate actions cannot be determined here.

## 5. Seamless matching, failures, and usage

### 5.1 Request and candidate selection

`enrich_with_seamless()` sends a `Token` authentication header and the following initial JSON shape, with values from the fresh Dynamics read: [S1, S3]

```json
{
  "companyName": ["<Dynamics name>"],
  "companyCity": ["<city if present>"],
  "companyState": ["<state if present>"],
  "companyCountry": ["<country if present>"],
  "limit": 5
}
```

Absent location entries are empty arrays. Only TX, NY, CA, and FL are explicitly expanded to full state names for the request. Existing website and telephone are used locally to compare candidates, **not sent as search criteria**. Account ID, description, employee count, NAICS and selected-field list are not sent to Seamless. [S3]

A usable candidate must have `domain` or an extractable phone. Phone extraction uses `phones` or `phone`, takes the first comma-separated string or first list element if it is a string, and ignores structured phone objects. A candidate with useful NAICS, postal code, description, or employees alone is discarded. A `website` value can assist confidence matching but is not sufficient for the initial usability check and is not mapped as the output website. [S2–S4]

If the initial search has **no usable candidates**, one fallback sends only `companyName` and `limit: 5` to the same endpoint. It does not retry errors. If usable candidates exist but all fail the later company-name gate, no fallback occurs. If the initial Account has no location, the fallback is effectively the same name-only search with empty arrays omitted. [S3]

Name matching lowercases, removes punctuation, collapses whitespace, and strips trailing legal suffixes. It accepts equal normalized names, multiword names whose shorter token set is contained in the other under the implementation's token-count rule, or a `SequenceMatcher` ratio of at least 0.90. These are heuristics, not legal-entity verification. [S1–S2]

Confidence counts equal normalized website, phone, country, state, and a matching name: 20 points each. Website comparison uses hostname without `www.`; phone comparison strips nondigits and uses the last ten digits when available. City is not one of these five confidence fields. Ranking is lexicographic: confidence first, then a secondary score for exact/substring name, city/state/country, and a domain containing the first source-name word. A company-name match is required; **no numeric confidence minimum is enforced**. Ties retain the first provider result. Conflicting location, domain, or phone does not explicitly disqualify a candidate. [S2–S3]

The adapter returns nine mapped columns plus `confidence_score`, `matched_fields`, and `match_checks`. Neither enrichment service uses confidence as an additional acceptance gate or persists those match details with the update. Test source explicitly asserts that a name-only candidate with confidence 20 is accepted. [S4, T1]

### 5.2 Failure and credit behavior

| Condition | Manual | Automatic |
| --- | --- | --- |
| Blank Dynamics company name | `no_match`, no provider, no attempted marker | `no_match`; PATCH attempted marker and timestamp |
| No requested blank fields / no automatic credit-worthy blanks | Manual: no provider or PATCH | Automatic: no provider; PATCH attempted marker and timestamp |
| Budget unavailable / exhausted | Failed / `skipped_credit_limit`; no provider | Same; leaves attempted marker unchanged |
| Missing provider key | Adapter raises; no manual usage increment | Explicit configuration check before provider; no usage increment |
| Provider transport/HTTP/JSON failure | Failed; no manual usage increment | Failed; increments usage once after adapter attempt, even on error |
| No usable matching candidate | One or two requests; usage increments once; `no_match`, no PATCH | One or two requests; usage increments once; PATCH attempted marker and timestamp |
| Provider returns no valid selected values | `no_updates_needed`, no PATCH | Completes attempt; marker/timestamp PATCH even if no data added |
| Usage increment fails | Failed before CRM write | Logged; does not prevent subsequent CRM write |
| Dynamics PATCH fails or response is lost | Failed; uncertain flag for transport errors | Failed; history records uncertainty for transport errors |

References: B5–B7, H1–H3, S3, U1.

The weekly limit is **2,000 local increments**, reset on the local calendar's Monday week start. It is not a provider-enforced reservation or a per-organization budget. `can_make_request()` checks only `credits_used < WEEKLY_LIMIT`; it does not stop based on provider-reported remaining balance. The counter is a synchronous JSON read/modify/write with no lock or cross-process reservation. Corrupt JSON resets usage to zero. Separate instances may have separate files, and concurrent writers can lose increments. [U1]

The adapter reads `X-PublicAPI-Credits` or `X-Credits-Remaining` into local balance telemetry where present. That balance write is best-effort. One or two provider HTTP attempts still produce only one usage increment. Automatic PostgreSQL history separately counts individual dispatched searches. Manual calls have no active automatic-history context, so provider-history hooks perform no database write. No provider-result cache, idempotency key, provider request reservation, HTTP 429 backoff, `Retry-After` handling, or retry-on-5xx logic exists in this path. The batch's one-second pause is only a per-request-loop pacing measure. [S3, H3, B5–B7, U1]

## 6. Field-level enrichment inventory

Manual update condition **M**: selected by user, blank in the fresh Dynamics read, acceptable company candidate, usable normalized provider value, available budget, and successful PATCH. Automatic condition **A**: Account not previously marked attempted, nonblank name, at least one blank credit-worthy field, available configuration/budget, acceptable candidate, and this field blank. Automatic fills any usable blank supported field once a lookup is justified. Existing nonblank values are not intentionally overwritten, but the concurrent-edit race applies to all data fields. [B4–B7]

| Account field | Dynamics logical column | Enrichment source | Transformation / validation | Update condition | Existing values overwritten? | AI? |
| --- | --- | --- | --- | --- | --- | --- |
| Company name | `name` | Existing CRM input / Seamless candidate name for matching | Name normalization only for comparison | Never an enrichment output | No | No |
| Website | `websiteurl` | Seamless `domain` only | Adapter prepends `https://` if not starting with `http`; manual ensures HTTP(S), hostname, no credentials or whitespace; auto lacks equivalent URL validation | M / A; credit-worthy for A | Blank-only intent; race possible | No |
| Telephone | `telephone1` | Seamless `phones` or `phone` | First string/list-string phone; trim. Digit normalization is for matching only; no output phone-format validation | M / A; credit-worthy for A | Blank-only intent; race possible | No |
| Description | `description` | Seamless `description` | Manual nonempty trimmed string; auto general normalization; no generated text or factual check | M / A; alone cannot initiate A | Blank-only intent; race possible | No |
| Employee count | `numberofemployees` | Seamless `employeeCount` | Manual int/string only, no boolean, strip commas, ASCII digits, 0–2,147,483,647; auto `int(str(value).replace(',', ''))` without equivalent explicit range/sign guard | M / A; credit-worthy for A | Blank-only intent; zero preserved | No |
| City | `address1_city` | Seamless `city` | Manual nonempty trimmed string; auto general normalization | M / A; alone cannot initiate A | Blank-only intent; race possible | No |
| State / province | `address1_stateorprovince` | Seamless `state` | Manual canonical US/Canadian abbreviation if recognized, otherwise trimmed original; auto does not apply this output-state normalization | M / A; alone cannot initiate A | Blank-only intent; race possible | No |
| Country | `address1_country` | Seamless `country` | Manual nonempty trimmed string; auto general normalization; matching aliases do not canonicalize stored output | M / A; alone cannot initiate A | Blank-only intent; race possible | No |
| Postal code | `address1_postalcode` | Seamless `postCode` | Requires string, trims; no numeric conversion or geographic format check; preserves leading zeros | M / A; credit-worthy for A | Blank-only intent; race possible | No |
| NAICS classification | `cr73c_naicscode` | Seamless `naicsCode` | Integer or string; reject bool/float/list; exactly 2–6 ASCII digits; preserve text/leading zeros; no official taxonomy validation, padding or inference | M / A; credit-worthy for A | Blank-only intent; race possible | No |
| Street address | Conventional `address1_line1/2/3`; no mapped target in this implementation | None consumed | No mapping | Unsupported | No enrichment write | No |
| Revenue | Conventional `revenue`; no mapped target in this implementation | None consumed | No mapping or revenue parsing | Unsupported | No enrichment write | No |
| Industry / sector / subsector | `new_sector`, `new_subsector` are read/filter/display fields; no mapped `industrycode` output | Existing CRM only in this flow | No provider industry mapping | Unsupported as enrichment targets | No enrichment write | No |
| Legacy employees | `new_employees` | None from enrichment | Used in older quality reporting; not fallback for canonical employees | Unsupported | No enrichment write | No |
| Legacy NAICS text | `new_naicstext` | None from enrichment | Used in older quality reporting; not fallback for canonical NAICS | Unsupported | No enrichment write | No |
| Data source | `new_datasource` | None from enrichment | No provider attribution write | Unsupported | No enrichment write | No |
| Email | `emailaddress1` | None from shared adapter | Legacy helpers/revert routes do not make this a supported tab field | Unsupported | No enrichment write | No |
| Data Health classification / score | `cr73c_datahealth`, `cr73c_datahealthscore` | Existing CRM | Filter / display only; no local score PATCH | Never written by enrichment | No | No |
| Attempt marker | `cr73c_enrichmentattempted` | Application-generated boolean | Set `true` on completed automatic evaluation | Automatic only, including no match/no paid lookup needed | Writes control flag; manual does not touch it | No |
| Last attempted time | `cr73c_enrichmentlastattemptedon` | Application UTC clock | UTC timestamp to seconds, same PATCH as automatic marker/data | Automatic completed evaluation only | Writes current control timestamp | No |

Conventional street/revenue/industry column names above are identifiers for orientation, **not verified tenant schema support**. The supported nine columns and two automatic control columns are verified code targets. Provider-side availability of revenue, street, or industry does not add support without a mapping. Neither description nor NAICS is synthesized when absent. General automatic normalization can pass non-string nonblank values through for several text targets, increasing rejection risk. There are no comprehensive text-length, phone, geographic-consistency, employee-source freshness, or NAICS taxonomy checks. [B4, B6, S4, L1]

## 7. Eligibility, repeatability, and completion tracking

### Manual

The search defaults to Accounts missing at least one of the nine canonical fields. Explicit missing-field selection supports AND/OR. The backend OData missing check uses null/empty string, whereas UI and Python eligibility recognize whitespace-only strings too; this can omit whitespace-only CRM rows before Python gets to inspect them. No attempted-flag filter, success-history gate, country restriction by default, or Account-active-status condition is added by this enrichment search. [F2, B1–B2]

The Data Health filter is optional and uses **`cr73c_datahealth` choice values**, not a numerical score threshold: poor 732660000, needs enrichment 732660001, good 732660002, excellent 732660003. The displayed `cr73c_datahealthscore` is separate. Completeness is another separate, local presence metric: 20 points each for website, phone, description, employees, and a complete city/state/country group. Postal and NAICS do not contribute to that score. No Data Health score is recomputed/written by the enrichment implementation. [B2]

Any Account ID submitted to the manual endpoint is evaluated against current selected blank fields; it need not have originated from the displayed search. Previously attempted or successfully enriched Accounts can be enriched again when selected fields remain blank. A new request for already populated selected fields skips the provider, but a prior no-match or missing provider values can lead to repeated paid lookups. Manual processing never sets/clears the automatic attempted flag. [B4–B5]

### Automatic

`enrich_one_account()` checks the global/background automatic policy, reads the Account, and skips if `cr73c_enrichmentattempted is True`. Otherwise only missing website, phone, employees, postal code or NAICS justifies a lookup. Description/city/state/country may be filled from that same response but cannot independently trigger it. No created-date, country, Data Health or score condition is checked in this service. Whether the external flow only submits newly created Accounts is unverified. [B6–B7]

Completed no-match and no-paid-enrichment-needed evaluations set the attempted flag and timestamp, just as successful enrichment does. Thus **attempted does not mean successfully enriched**. Provider/configuration/read/budget failures leave the marker unchanged; Dynamics write failures do not establish confirmed completion. A later automatic delivery skips a completed no-match even if data becomes available later. There is no built-in scheduled retry or refresh interval after completion. Manual re-enrichment remains possible. [B6–B7]

Automatic history statuses distinguish updated, no match, no updates needed, duplicate delivery, credit limit and failed. Home status reads prefer the latest non-duplicate attempt, exclude `skipped_already_attempted` from choosing the outcome, and treat unfinished rows as processing/delayed rather than success. Home's “successful” grouping includes both actual enrichment and “no paid enrichment needed”; that metric is broader than “CRM fields added.” [H1, H4]

### Manual versus automatic comparison

| Aspect | Enrich Accounts tab | Automatic / Power Automate |
| --- | --- | --- |
| Entry | `/accounts/enrichment-run` | `/accounts/enrich-one/{account_id}` |
| Processing | Sequential batch in web request, 1s pause per Account | One Account in web request; external callers may overlap |
| Fields | User-selected subset of nine | All blank supported fields after paid-lookup eligibility |
| Initiating missing-field policy | Any selected supported blank field | Five credit-worthy fields only |
| Repeat gate | None beyond current blank fields | Persistent attempted flag |
| Provider / matching | Shared Seamless adapter | Same adapter |
| Validation | Stricter manual URL/integer/text rules | Separate, weaker normalizer for several types |
| Usage accounting on provider error | No increment | One increment after adapter attempt |
| Attempt marker / timestamp | Not written | Written on completed evaluations |
| History | Browser response + local metrics JSON | PostgreSQL attempt rows and sanitized operational metadata |
| User identity / organization in outcome history | Not retained in local change entries | Not included in automatic history schema |
| Background policy switches | Explicit manual action not disabled by these switches | Global and automatic switches gate service and route |
| Durable queue / resume | None | None in this implementation; external flow behavior unknown |

Older `/accounts/enrich/{id}` and `/accounts/enrich-all` reuse manual `enrich_account()` with a default set of seven fields, excluding postal and NAICS. The legacy bulk selector fetches only up to ten US Accounts with null website or phone. These routes and the mock `/accounts/enrichment-preview` do not describe the current tab's actual execution. `enrich_single_account_test()` contains synthetic test values and unresolved variables; no production caller was found and it is not a reachable enrichment branch. [B3, B5–B7]

## 8. PostgreSQL, logging, and history

**Manual:** there is no enrichment-history SQL in `enrich_selected_accounts()` or `enrich_account()`. Seamless's history helpers are no-ops without an active `AutomaticAttempt`. Metrics count processed invocations, not provider calls or unique Accounts. Processed entries retain only timestamps, capped at 500. Successful updates retain company name, timestamp and changes, capped at 50 entries; dictionary changes assign `old: null`, not the exact original value (which may have been whitespace). No Account ID, actor, organization, provider candidate ID, confidence, or per-attempt failure history is stored there. A metrics increment error occurs before the main per-Account read checks and can fail that Account in the outer loop. [B5, H3, U2]

**Automatic:** `automatic_enrichment_request()` establishes a context-scoped attempt UUID. It persists receipt, start, one checkpoint after each Seamless HTTP attempt, and completion. Each checkpoint opens a connection and performs two `SET LOCAL` statements and one `INSERT ... ON CONFLICT(id) DO UPDATE`, committing through the database context manager. A normal lookup with one/two provider attempts therefore performs four/five upserts to **one history row**, not four/five independent history records. A skipped invocation without provider activity normally performs three upserts. [H1–H3, D1]

History retains Account ID/name/created time; received, start and completion timestamps; status, reason and error category; provider-called boolean and actual dispatched-search count; confirmed updated field names; and completion uncertainty. It does not retain raw provider payloads, field values, match confidence, or credentials. History persistence failures are logged and swallowed; they are observability gaps rather than proof the CRM write failed. Cancellation attempts a shielded interruption checkpoint while leaving the attempt open. A hard process kill can still leave incomplete rows or a gap between a provider dispatch and its `finally` checkpoint. [H1–H3]

`maintenance_account_observations` and related Home snapshot tables are populated by separate discovery/reporting workers reading CRM metadata and Data Health. They are not enrichment queues. The maintenance worker explicitly describes its purpose as observations/counts with no enrichment. The manual success path only clears in-memory caches; it does not synchronize those durable reporting models. [H4, W1, B3]

**Database overhead distinction:** Account values are not read from PostgreSQL during the actual enrichment loop. Authentication does read PostgreSQL per protected HTTP request. In the current route stack, middleware and `require_user` separately resolve the token/user; each resolution checks the auth signing bootstrap row and reads the application user (normally four SELECTs total per authenticated search/batch request). A machine-key automatic request bypasses user-token reads. These counts exclude cold-process database initialization, transaction statements, and reporting side effects. `get_database_connection()` can initialize business schemas once per process; this code was inspected, never invoked by this audit. [A1–A2, D1]

## 9. Performance and API/cost analysis

### 9.1 Per-Account costs

Let `E` be Accounts that reach the provider, `F` those whose first response has no usable candidate and triggers fallback, and `U` Accounts with a successful or attempted data PATCH.

- Seamless HTTP dispatches: **`E + F`**, normally 1–2 per eligible Account, 0 for early skips. A first-request error prevents fallback.
- OpenAI dispatches: **0**.
- Manual Dynamics: one individual GET for each processed Account whose read is attempted, plus one PATCH only when usable selected updates exist; normally 1–2 calls per Account. No per-field PATCH and no `$batch` request.
- Automatic Dynamics: one GET, usually one PATCH for completed evaluation, including no-match/no-updates-needed. Already-attempted, configuration/budget/provider-failure paths generally perform only the GET; globally disabled returns do not fetch the Account.
- Entra: shared cached tokens, not one token request per Dynamics read/write; cold process/token expiry may add calls. Source token lifetime defaults to 3,600 seconds when omitted by Entra and refresh skew is 60 seconds. Live expiry/instance count is unknown.
- Manual PostgreSQL enrichment reads/writes: **0 per Account in the core loop**; authentication reads occur per HTTP batch/search request.
- Automatic PostgreSQL: normally `3 + p` history upserts per invocation with `p` provider dispatches, plus two timeout-setting statements per checkpoint and commits; no history SELECT in the core automatic service.
- Local disk: manual processed metrics each Account, usage load/check and increment for provider success, balance update if header present, and successful-change metrics. Automatic uses usage/balance JSON but not the manual processed/success metrics helpers. These synchronous file operations can block the async web event loop. [B4–B7, H1–H3, U1–U2, A3]

### 9.2 Volume estimates

Assumptions: all N Accounts are valid, named, have eligible blanks, reach Seamless, and receive at least one usable value; each patch is attempted/confirmed; no errors, skips, duplicate submissions, or rate limiting; one or two Seamless searches per lookup; warmed database schema. **10,000 is a planning scenario, not a supported single-tab result set or practical single request.** It would require partitioned searches, multiple batches and multiple weekly budgets. The same budget limitation applies to any scenario exceeding 2,000 provider-invocation increments in one week.

| N Accounts | Seamless HTTP searches | OpenAI | Dynamics individual GETs | Dynamics PATCHes | Dynamics enrichment total, excluding discovery | Manual core enrichment-history SQL | Automatic history upserts if each gets one/two searches | Manual minimum sleep time alone |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 100 | 100–200 | 0 | 100 | 100 | 200 | 0 | 400–500 | 100 seconds |
| 1,000 | 1,000–2,000 | 0 | 1,000 | 1,000 | 2,000 | 0 | 4,000–5,000 | 16m 40s |
| 10,000 | 10,000–20,000 | 0 | 10,000 | 10,000 | 20,000 | 0 | 40,000–50,000 | 2h 46m 40s |

Automatic counts describe N separate invocations; there is no automatic batch loop or mandatory one-second pause. Manual SQL “0” excludes the shared authentication reads and process initialization described above. For N candidates rather than N successful updates, replace PATCH count with actual Accounts reaching a write; for early-skipped Accounts, reduce provider count accordingly. With no new week/reset and a single reliable shared counter starting at zero, a 10,000-Account manual request could still read all 10,000 Accounts and sleep after each but at most 2,000 would pass the provider budget check. Concurrent/local-file anomalies can violate that intended limit. [B5–B7, U1]

### 9.3 Discovery amplification and large-batch limitations

For UI batch index `k` counted from 1, with 25 requested results and Dynamics pages actually containing 250 qualifying rows, discovery needs approximately `ceil(k/10)` Dynamics GETs. Because each backend request restarts at the first Dynamics page, reading N results costs `sum(ceil(k/10), k=1..ceil(N/25))`, not just `ceil(N/250)`.

| Accounts loaded | Frontend search GETs | Estimated Dynamics discovery GETs | Notes |
| ---: | ---: | ---: | --- |
| 100 | 4 | 4 | Same first Dynamics page read four times |
| 1,000 | 40 | 100 | Repeated reads of earlier pages |
| 5,000 | 200 | 2,100 | Per-query UI/search cap |
| 10,000 across two disjoint 5,000-result searches | 400 | 4,200 | Hypothetical partitioning, not one searchable 10,000-row stream |

Assumes cold browser cache, exact provider page size, sufficient matching results, and no timeout; fewer returned rows or Python-filtered rows can increase requests or hit the 20-request cap before the target is reached. Identical cached/in-flight browser GETs reduce repeats, but different page parameters are different cache keys. Each completed manual batch adds a forced first-batch search (typically one more Dynamics GET under these assumptions). Each search/batch request also incurs authentication reads. Concurrent CRM changes can shift offset-like results between UI requests: frontend deduplication removes repeated IDs but cannot recover omitted Accounts. [F2–F3, B2, R1]

Manual batches cannot meet the 300-second browser timeout at 1,000 or 10,000 Accounts even with zero network latency; their sleeps alone exceed it. A 100-Account batch may also exceed the timeout after network calls. Server/proxy timeouts, disconnect cancellation, and whether processing continues after a browser timeout are deployment-dependent. The manual route has no explicit total-job deadline or recoverable job status, unlike the unrelated bounded report infrastructure. [F2, B3, B5, R1]

### 9.4 Monetary costs and avoidable calls

There is no authoritative dollar-per-search or dollar-per-credit rate in these execution paths. Do **not** equate the local 2,000 increment limit with 2,000 billable HTTP searches. A fallback is an additional search without an additional usage increment. Manual provider failures consume no local increment even though a request may have reached Seamless; provider charging on such outcomes is unknown.

If a contract charges `c` per search, estimated Seamless variable cost is `(E + F) × c`, giving 100c–200c, 1,000c–2,000c, and 10,000c–20,000c for the table above. If charging is per returned record, reveal, subscription allocation, or another credit rule, that formula is inapplicable; use actual contract terms and reconciled provider usage. OpenAI enrichment token cost is **zero**. Dynamics licensing/API entitlement, throttling limits, PostgreSQL hosting and web-worker costs cannot be priced from this code. No live pricing lookup is used because this is a repository-only investigation.

Avoidable external calls include repeated manual no-match/partial-value attempts, same-Account overlapping requests, duplicate IDs in a submitted batch, semantically identical name-only fallback, repeated discovery scans, and automatic re-delivery after a provider call but before an attempted-marker write. A duplicate ID later in one sequential batch may skip Seamless if the first pass populated every selected field; if blanks remain, it can call again. No per-field provider request multiplication occurs: nine selected fields share one adapter invocation. [B2, B5–B7, S3]

## 10. Risks and prioritized recommendations

These are proposed follow-up changes only. Severity describes potential impact, not evidence that a live incident occurred.

| Priority | Verified mechanism / inferred consequence | Proposed improvement |
| --- | --- | --- |
| P1 | **Matching risk:** name-only matches accepted; ties pick first candidate; contradictory location/domain is not a rejection. Homonymous entities, subsidiaries and similar names can populate the wrong company's data. Confidence is discarded after ranking. [S2–S4] | Require corroborating identifiers or explicit review for weak/ambiguous matches; reject strong conflicts; retain selected candidate ID, confidence and evidence. |
| P1 | **Organization access boundary:** middleware enforces `main` module, but manual route ignores `_user` after authentication. CRM reads/writes use a single configured application identity/API URL with arbitrary submitted Account IDs; no organization-to-Account ownership predicate or separate spend permission exists here. History/usage has no organization scope. Actual cross-organization exposure depends on deployment/data model. [A1–A3, B1, B3–B5, H1, U1] | Define intended shared-CRM access policy; enforce organization/account scope and enrichment permission server-side; partition budgets/history where required. Verify Dataverse service-principal permissions. |
| P1 | **Concurrent overwrite:** no ETag, `If-Match` or second read between missing-field check and PATCH. Valid values added by another writer can be overwritten. [B4–B5, B7] | Use Dataverse optimistic concurrency and re-evaluate blanks on conflict; never blindly replay uncertain patches. |
| P1 | **Unrecoverable large manual jobs:** one long web request, no maximum batch size, durable queue/checkpoint, job ID or resume mechanism. Browser timeout can hide partial success; a retry may overlap a still-running original. [F2, B1, B3, B5] | Add bounded batches, durable job/Account states, progress retrieval, idempotency keys and restart-safe checkpoints; preserve per-Account partial outcomes. |
| P1 | **Cost guard is non-atomic and not a request counter:** local unlocked JSON, per-instance persistence, corruption resets, one increment for two HTTP calls, manual errors uncounted, balance not enforced. Concurrent requests can overspend or corrupt/lossily update telemetry. [U1, S3, B5, B7] | Centralize atomic reservation and actual-request accounting; reconcile against authoritative provider balances/contract rules; handle failed dispatch versus charged request separately. |
| P1 | **Duplicate attempts:** automatic checks attempted flag before calling but has no atomic in-flight claim; manual has no attempted gate or request/ID deduplication. Automatic/manual runs can overlap. [B5–B7] | Introduce per-Account leases and idempotent dispatch; deduplicate IDs; distinguish deliberate refresh from duplicate delivery. |
| P2 | **History gaps:** manual failures/no-matches live only in a response, and success log is capped at 50, keyed by company name. Automatic history is best-effort and may be incomplete; provider identity/confidence and actor absent. [H1–H3, U2] | Unified durable manual/automatic attempt records with actor/org, candidate provenance, confirmed changes and explicit incomplete/uncertain states; configurable retention. |
| P2 | **Attempt marker conflates evaluation with success:** no-match/ineligible automatic evaluations permanently skip later automatic calls. Manual success does not mark automatic completion. [B5–B7] | Separate attempt/success/provider-check timestamps, retry policy and cooldown; retain intentional no-paid-lookup outcomes without treating them as fields added. |
| P2 | **Rate limiting/retries:** one-second loop pause is not global throttling; fallback can dispatch immediately; concurrent user/Power Automate requests bypass a shared rate limiter. No 429/5xx backoff. [B5, S3] | Central provider concurrency/rate control; bounded jittered retries respecting `Retry-After`; retry safely before/after writes according to confirmed state. |
| P2 | **Validation drift and data quality:** automatic URL/text/integer handling is weaker; NAICS syntax is not taxonomy verification; phone/description/country/postal lack substantive validation. Unsupported data types can cause an entire PATCH to fail. [B4, B6, S4] | Share a typed validation layer with provider provenance, field lengths, supported schema types, geography checks, nonnegative bounded employees and explicit NAICS taxonomy/version policy. |
| P2 | **Missed usable data and redundant fallback:** initial usability requires domain/phone, discarding NAICS/postal-only candidates; no name fallback after usable but rejected names; no-location fallback repeats equivalent criteria. [S3–S4] | Make candidate usability reflect requested fields; avoid redundant searches; retain conservative identity checks rather than broadening matching silently. |
| P2 | **Search amplification and moving results:** each UI page scans from the start; only browser GET caching; results can shift, and whitespace-only blanks can be filtered out in Dynamics. Backend search deadline is shorter than the workspace suggests. [F2–F3, B2, R1] | Use validated continuation/cursor or stable query sessions; align missing-value semantics; measure request amplification and timeouts; retain bounded scans. |
| P2 | **Partial/uncertain failures:** earlier Accounts remain updated when later ones fail; response loss can leave an applied PATCH reported as uncertain; no automatic reconciliation, rollback or provider-cache reuse. [B5, H2–H3] | Reconcile uncertain writes against CRM before retry; expose resumable per-Account outcomes; reuse safely matched provider results within a controlled freshness window. |
| P3 | **Operational telemetry and privacy:** manual local audit stores company values and JSON writes are synchronous/unlocked; automatic provider exceptions can be logged with traceback/response text while persisted history is sanitized. Exact live logging exposure is unverified. [U2, S3, B7, H2] | Structured sanitized logs, controlled access/retention and durable nonblocking telemetry; avoid raw provider response logging. |
| P3 | **Reporting semantics:** canonical employees/NAICS enriched here differ from legacy quality-cache columns; manual updates do not directly refresh PostgreSQL snapshots. Home success metric includes “no paid enrichment needed.” [B2, H4] | Align canonical field/reporting models and clarify separate attempted, provider-called and fields-added metrics; reconcile snapshots explicitly. |

**AI hallucinations:** no application-side generative AI occurs in enrichment, so there is no reachable OpenAI hallucination channel here. Wrong-entity matching and stale/inaccurate provider data remain material risks. Seamless's internal use of AI cannot be verified from this repository.

**Interrupted-job recovery today:** manual: inspect CRM/current blanks and retry consciously; there is no durable manual job to resume. Automatic: an unset attempted flag permits another call (and another charge); an already-set flag prevents another lookup even when the response/history was lost. Open history rows are displayed as processing/delayed, not automatically resumed. Server-side Power Automate retry/reconciliation is outside the inspected implementation. No recovery action was executed by this audit.

## 11. Exact source reference index

| Ref | File and lines | Functions / evidence |
| --- | --- | --- |
| F1 | [frontend/src/landingPage.js:386–387](../frontend/src/landingPage.js#L386) | Mounts `EnrichmentWorkspace` for enrichment view |
| F2 | [frontend/src/components/EnrichmentWorkspace.js:84–90, 131–222, 258–322](../frontend/src/components/EnrichmentWorkspace.js#L84) | URLs, allowlist, `search`, `toggle`, `run`, query/scroll effects, selection, outcomes, confirmation |
| F3 | [frontend/src/apiClient.js:8–64](../frontend/src/apiClient.js#L8); [frontend/src/reportRequests.js:23–40](../frontend/src/reportRequests.js#L23); [frontend/src/auth.js:100–104](../frontend/src/auth.js#L100) | `getCached`, `invalidateApiCache`, `getReport`, cache clearing |
| B1 | [backend/app/routes/accounts.py:62–76, 203–239](../backend/app/routes/accounts.py#L62) | `ManualEnrichmentRequest`, `search_accounts_data_quality` |
| B2 | [backend/app/services/dynamics.py:268–269, 576–737](../backend/app/services/dynamics.py#L576) | `_is_missing_data_quality_value`, `_dynamics_data_quality_filter`, `_matches_data_quality_missing_filter`, `search_accounts_data_quality_from_dynamics` |
| B3 | [backend/app/routes/accounts.py:51–54, 465–495, 508–535, 563–574](../backend/app/routes/accounts.py#L465); [backend/app/services/dynamics.py:949–954](../backend/app/services/dynamics.py#L949) | Preview, `run_enrichment`, `enrich_one`, machine auth, legacy routes, cache invalidation |
| B4 | [backend/app/services/dynamics.py:223–240, 4170–4187, 4491–4535](../backend/app/services/dynamics.py#L4491) | `get_account`, `update_account`, manual allowlists, `validate_manual_fields`, `_normalise_manual_value` |
| B5 | [backend/app/services/dynamics.py:4538–4656](../backend/app/services/dynamics.py#L4538) | `enrich_account`, `enrich_selected_accounts`, `enrich_accounts`; legacy selector at [4018–4040](../backend/app/services/dynamics.py#L4018) |
| B6 | [backend/app/services/dynamics.py:4190–4254](../backend/app/services/dynamics.py#L4190) | Automatic fields, credit-worthy targets, `_is_blank`, `_normalise_enrichment_value`, `_mark_enrichment_attempted` |
| B7 | [backend/app/services/dynamics.py:4257–4424](../backend/app/services/dynamics.py#L4257) | `enrich_one_account`, completed/failed/skip policies; unreachable synthetic helper at [4427–4459](../backend/app/services/dynamics.py#L4427) |
| S1 | [backend/app/services/seamless.py:16–64](../backend/app/services/seamless.py#L16) | Endpoint, `normalize_naics_code`, `normalize_company_name`, `company_names_match` |
| S2 | [backend/app/services/seamless.py:67–126](../backend/app/services/seamless.py#L67) | Website/phone/country/state normalization, `extract_phone`, `get_match_confidence` |
| S3 | [backend/app/services/seamless.py:132–273](../backend/app/services/seamless.py#L132) | `enrich_with_seamless`, nested `search`, `score_match`, payload/fallback/ranking |
| S4 | [backend/app/services/seamless.py:275–303](../backend/app/services/seamless.py#L275) | Provider-to-Dynamics mapping |
| U1 | [backend/app/services/usage.py:5–84](../backend/app/services/usage.py#L5) | `WEEKLY_LIMIT`, `load_usage`, `can_make_request`, `increment_usage`, `update_total_credits_remaining` |
| U2 | [backend/app/services/metrics.py:116–211](../backend/app/services/metrics.py#L116) | `increment_processed`, `log_update`; loading/saving at lines 16–110 |
| H1 | [backend/app/services/account_enrichment_history.py:51–128](../backend/app/services/account_enrichment_history.py#L51); [backend/app/database.py:217–252](../backend/app/database.py#L217) | `AutomaticAttempt`, schema and `_write` upsert |
| H2 | [backend/app/services/account_enrichment_history.py:130–159](../backend/app/services/account_enrichment_history.py#L130) | `persist`, `automatic_enrichment_request`, interruption behavior |
| H3 | [backend/app/services/account_enrichment_history.py:162–199](../backend/app/services/account_enrichment_history.py#L162) | `note_account`, `note_phase`, `note_provider_request`, `persist_provider_activity`, confirmed fields and uncertainty |
| H4 | [backend/app/services/maintenance_home.py:30–67](../backend/app/services/maintenance_home.py#L30); [backend/app/services/maintenance_observations.py:238–266](../backend/app/services/maintenance_observations.py#L238) | Home statuses/latest nonduplicate attempt; observation upsert |
| A1 | [backend/app/main.py:71–120, 139–140](../backend/app/main.py#L71) | Module/path policy, `enforce_module_access`, router registration |
| A2 | [backend/app/routes/auth.py:89–98, 124–175](../backend/app/routes/auth.py#L160); [backend/app/services/application_users.py:128–133, 169–171](../backend/app/services/application_users.py#L169) | Signing-bootstrap lookup, JWT validation, `require_user`, `get_user_from_token`, live user lookup |
| A3 | [backend/app/services/auth.py:14–24, 58–95](../backend/app/services/auth.py#L58); [backend/app/services/dynamics.py:40](../backend/app/services/dynamics.py#L40) | Shared Dynamics identity/API root, `get_access_token`, `_request_access_token` |
| O1 | [backend/app/routes/ai.py:19–135](../backend/app/routes/ai.py#L19) | Separate `/ai/chat`, model/defaults, full prompt construction, Responses request and output |
| O2 | [frontend/src/components/AiChatBox.js:15–58](../frontend/src/components/AiChatBox.js#L15); [frontend/src/managementDashboard.js:552, 628](../frontend/src/managementDashboard.js#L552) | `sendMessage`, management-only UI mounts |
| L1 | [backend/app/services/locations.py:101–115](../backend/app/services/locations.py#L101) | `normalize_state_province` |
| D1 | [backend/app/database.py:30–42, 102–110, 660–695](../backend/app/database.py#L674) | Psycopg connections, cold initialization, auth/business transactions |
| R1 | [backend/app/services/report_refresh.py:257–277](../backend/app/services/report_refresh.py#L257); [backend/app/refresh_limits.py:18–50, 116–160](../backend/app/refresh_limits.py#L18) | Search `bounded_read` deadline and context-aware HTTP budgets; not enrichment job handling |
| W1 | [backend/app/background_processing.py:12–55](../backend/app/background_processing.py#L12); [backend/app/workers/maintenance_refresh.py:245–248](../backend/app/workers/maintenance_refresh.py#L245) | Automatic policy switches, no-enrichment observation worker |
| T1 | [backend/app/services/test_seamless.py:190–215](../backend/app/services/test_seamless.py#L190); [backend/app/services/test_manual_enrichment.py:194–216](../backend/app/services/test_manual_enrichment.py#L194) | Static test evidence: accepts confidence 20; partial batch success; two searches/one usage increment |

## 12. Items requiring later runtime or configuration confirmation

1. Which commit and uncommitted changes, if any, are deployed; actual environment overrides and process/instance topology.
2. Actual Seamless contract pricing, credit debit rules, rate limits, returned field types, provider candidate identifiers and data freshness.
3. Power Automate flow scope, trigger conditions, retry schedule, concurrency and any external AI actions.
4. Dataverse column types/limits and NAICS conventions; service-principal permissions; server-side plugins/flows that may modify/enrich records or calculate Data Health.
5. PostgreSQL history coverage/retention, open attempts, manual changes absent from history, JSON-file persistence and cross-instance divergence.
6. Real match accuracy, fallback frequency, no-match rate, batch latency, throttling, uncertain-write frequency and provider-versus-local billing reconciliation.
7. The intended organization boundary for the shared CRM and whether all `main` users should have permission to spend enrichment credits.

These cannot be confirmed from static source alone and were not probed during this investigation.
