# License Verification — POC

Automated license lookup and verification. A compact, enterprise-style web
interface for verifying professional licenses against official licensing
websites.

> **Prototype.** The UI shows **simulated sample data** for design review.
> Phase 3 adds a provider-neutral backend diagnostic with a Browserless
> adapter. Phase 4 Step 1 adds an offline Excel → website resolution →
> Texas search-input validation pipeline. Step 2A adds a provider-independent
> browser-session foundation and generic execution coordinator. There is still
> **no live Texas search or license verification** and no frontend/API wiring
> for prepared requests. The app opens in a clean empty state.

Although the initial POC references healthcare licensing sources, the
application is **profession-neutral**: it verifies any professional license,
not only nurses. Official source values such as *Registered Nurse* or
*Licensed Practical Nurse* are preserved because they are real license types
returned by a source — they are not UI labels.

## Tech stack

- **Frontend:** HTML5, CSS3, Vanilla JavaScript only. No frameworks, no
  bundlers, no Tailwind, no Node/npm, no TypeScript, no build step.
- **Backend:** Python 3.11+, FastAPI, Uvicorn, python-dotenv.
- **Browserless method:** the `cdp` method uses Playwright's async API over
  the documented Browserless CDP WebSocket endpoint. No local browser
  binaries are needed for a remote connection.
- **Excel parsing:** openpyxl, isolated from website adapters and the
  Browserless provider.
- **Tests:** Python `unittest` plus FastAPI's `TestClient` (test-only `httpx2`).

## Project structure

```
license-verification/
├── frontend/
│   ├── index.html                  # app shell / markup (Excel-only input)
│   ├── style.css                   # design system / themes (light + dark)
│   └── script.js                   # UI behavior + simulated sample runs
├── backend/
│   ├── __init__.py
│   ├── main.py                     # FastAPI app, health, Connection Test API, static serving
│   ├── config.py                   # common config; provider-name validation
│   ├── verification_requests.py    # Step 1 parser → resolver → Texas validator batch
│   ├── verification_execution.py   # generic prepared-batch execution coordinator
│   ├── automation/
│   │   ├── __init__.py
│   │   └── contract.py             # provider-independent browser session contract
│   ├── excel/
│   │   ├── __init__.py
│   │   ├── models.py               # parsed workbook/row models
│   │   └── parser.py               # generic workbook I/O and normalization
│   ├── sites/
│   │   ├── __init__.py
│   │   ├── resolver.py             # offline URL → supported-site resolution
│   │   └── texas_board/
│   │       ├── __init__.py         # approved Texas URL/site constants
│   │       └── validator.py        # Texas search-input rules
│   ├── test_data/
│   │   └── phase4_excel_parser_sample.xlsx  # optional local manual input (ignored)
│   ├── .env.example                # non-secret common template
│   └── providers/
│       ├── __init__.py
│       ├── contract.py             # provider-neutral contract and result types
│       ├── selector.py             # explicit selection, lazy vendor import
│       └── browserless/
│           ├── __init__.py
│           ├── adapter.py          # implements the outer provider contract
│           ├── config.py           # shared Browserless settings/validation
│           ├── contract.py         # internal method interface/result
│           ├── selector.py         # explicit method selection, lazy import
│           ├── cdp/
│           │   ├── __init__.py
│           │   └── client.py       # Playwright over CDP + session cleanup
│           └── .env.example        # non-secret Browserless template
├── tests/
│   ├── __init__.py
│   ├── test_provider_selection.py
│   ├── test_browserless.py
│   └── test_api.py
├── requirements.txt
├── .gitignore
└── README.md
```

Local-only `backend/.env`, `backend/providers/browserless/.env` and `.venv/`
are ignored by Git. Non-secret `.env.example` templates remain trackable.

## Run locally

From the project root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Then open:

```
http://127.0.0.1:8000/
http://127.0.0.1:8000/api/health
http://127.0.0.1:8000/docs
```

If port 8000 is occupied, use another loopback port such as `8001`.

No `playwright install` is required: Playwright is used only to connect to
Browserless's remote browser, not to launch a local one.

## Configuration

### Common settings

`backend/config.py` loads common configuration from `backend/.env` (resolved
relative to the module) or the process environment. Process environment
values take precedence. The file is parsed with `dotenv_values`, so it does
not mutate the process environment.

| Key | Location | Required | Default | Meaning |
|---|---|---|---|---|
| `BROWSER_PROVIDER` | process env or `backend/.env` | No | `browserless` | Selects exactly one implemented provider. Empty or unsupported values fail startup. |
| `ENABLE_PROVIDER_CONNECTION_TEST` | process env or `backend/.env` | No | `false` | Registers the developer Connection Test API. Accepts `true`/`false` case-insensitively; empty or invalid values fail startup. |

Only `browserless` is implemented. `browserbase`, `pydoll` or any other name
fails clearly at startup; there is no fallback.

### Connection Test API flag

`ENABLE_PROVIDER_CONNECTION_TEST` is core backend configuration, not
Browserless-specific configuration. It is evaluated once when the application
starts, so changing it requires restarting or redeploying the backend. There
is no hot reload or UI toggle.

| Value | Behavior |
|---|---|
| absent or `false` | `POST /api/providers/test-connection` is not registered. Requests return HTTP 404, the route is absent from OpenAPI/docs, and no provider probe, browser session or Browserless credit is used. |
| `true` | The Connection Test API is registered and documented. An explicit call uses the configured provider/method and can consume Browserless credits. |

This flag is **not authentication**. An enabled endpoint can be called by
anyone with access to the server. Keep it disabled on public deployments and
during normal client demos; enable it only for controlled developer testing.
The previous `POST /api/providers/probe` route was removed and returns 404 in
both modes.

### Browserless settings

These keys belong exclusively to `backend/providers/browserless/`. The
provider reads its own `.env` with `dotenv_values` in isolation; the file
does not mutate the process environment and does not communicate with
`backend/.env` directly.

| Key | Required | Default | Meaning |
|---|---|---|---|
| `BROWSERLESS_API_KEY` | Yes for readiness/live probes | — | Browserless API token. Never commit it. |
| `BROWSERLESS_METHOD` | No | `cdp` | Selects the Browserless method. Only `cdp` is implemented; empty, unknown, `bap` and `browserql` values are rejected. |
| `BROWSERLESS_ENDPOINT` | No | `wss://production-sfo.browserless.io/stealth` | Exact approved CDP WebSocket endpoint. Must use `wss://`, port 443 (implicit or explicit) and either the root path or `/stealth`; no userinfo, query string or fragment. Do not put a token in this URL. |

Method selection is a second, Browserless-internal boundary. The outer
provider selector chooses `browserless`, then the Browserless method selector
chooses exactly one method. Only the selected method module is imported.
There is no fallback, discovery, parallel execution or automatic switching.
The existing local `.env` does not need the new setting because absent values
default to `cdp`; an owner may optionally add `BROWSERLESS_METHOD=cdp`.

Documented Browserless regions include:

| Region | Host | Allowed in this build |
|---|---|---|
| US West (default) | `wss://production-sfo.browserless.io` | Yes |
| Europe UK | `wss://production-lon.browserless.io` | No — requires owner approval and allowlist update |
| Europe Amsterdam | `wss://production-ams.browserless.io` | No — requires owner approval and allowlist update |

### CDP endpoint security

The same pure validator is used in two places:

1. `load_browserless_config()` before local readiness is reported;
2. `CdpMethod.probe()` before Playwright starts and before the API key is
   attached to any URL.

Policy:

- `wss://` only. `ws://`, HTTP, HTTPS and all other schemes are rejected.
- Exact hostname allowlist: `production-sfo.browserless.io`. Lookalikes,
  subdomains and arbitrary hosts are rejected.
- No userinfo, IP literals, fragments, query strings, control characters,
  whitespace, backslashes or ambiguous authority syntax.
- Port 443 only, implicit or explicit.
- Empty path, `/`, or `/stealth`.

The token is appended by the client only after validation, using URL
encoding. An invalid endpoint makes `provider_ready` false and makes the
probe return the existing sanitized 503 `configuration_error` response
without starting Playwright or opening a remote session.

TLS certificate verification is not disabled by the application or by the
connection options used here. Playwright/Node default certificate
verification applies.

**Redirect residual risk:** Playwright's `connectOverCDP` transport enables
WebSocket redirect following internally (`followRedirects: true`) and the
Python API does not expose an option to disable it. The transport strips
`Authorization`/`access-key` headers on redirect, but this implementation
places the token in the WebSocket URL query string. A server-controlled
redirect `Location` containing the token could therefore be followed. The
initial endpoint is allowlisted; redirect destinations are not independently
re-validated by this application. This is a disclosed residual transport
limitation, not comprehensive redirect protection.

Configure locally without exposing the token:

```bash
cp backend/providers/browserless/.env.example backend/providers/browserless/.env
# Edit backend/providers/browserless/.env locally; never commit it.
```

Or inject the token through the process environment:

```bash
export BROWSERLESS_API_KEY="..."
```

Missing credentials do **not** prevent the frontend, health endpoint or API
docs from starting. They make `provider_ready` false and make the Connection
Test API return a sanitized 503 when the API is enabled.

## Backend architecture

```
Existing frontend (unchanged)
          |
      FastAPI (backend/main.py)
          |
  Connection Test API /api/providers/test-connection
     registered only when ENABLE_PROVIDER_CONNECTION_TEST=true
          |
  Common contract (backend/providers/contract.py)
     no vendor imports
          |
  Provider selector (backend/providers/selector.py)
     explicit registration; lazy import
          |
          +----> Browserless adapter (adapter.py)
          |         |
          |         v
          |   Browserless method contract + selector
          |     contract.py / selector.py
          |         | BROWSERLESS_METHOD=cdp
          |         v
          |   cdp/client.py (Playwright over CDP) ----> Browserless cloud
          |         config.py (shared settings)
          |
          + - -> Browserbase        FUTURE ONLY — NOT IMPLEMENTED
          + - -> Pydoll             FUTURE ONLY — NOT IMPLEMENTED
          + - -> Other providers    FUTURE ONLY — NOT IMPLEMENTED
          + - -> bap / browserql    FUTURE ONLY — NOT IMPLEMENTED
```

Only the selected provider and the selected Browserless method are
instantiated. There is no automatic fallback, parallel execution, discovery
or boolean per-provider/per-method flag. Import direction is always
core/API -> outer contract/selector -> provider adapter -> method
contract/selector -> selected method module. The common contract and API
never import Browserless endpoints, tokens or response details.

### Connection Test execution and cleanup

```
POST /api/providers/test-connection
  (only registered when ENABLE_PROVIDER_CONNECTION_TEST=true)
  -> outer selector creates the configured provider
  -> adapter validates local Browserless configuration
       -> missing/invalid method, credentials or endpoint:
          sanitized configuration error, no network call
  -> Browserless method selector creates the configured method (cdp)
  -> cdp/client.py re-validates the approved endpoint
       -> invalid: sanitized configuration error, no Playwright/network
  -> starts Playwright
  -> attaches the token and calls connect_over_cdp(wss://...?token=...)
  -> use the remote default context, open a page
  -> navigate to the fixed benign target https://example.com/
  -> read title and HTTP status
  -> finally: browser.close()  (documented Browserless session release)
  -> finally: playwright.stop() with the existing 10s cleanup bound
       -> failure: one sanitized WARNING; result unchanged
       -> timeout: one sanitized WARNING; result unchanged
  -> normalize result
  -> return sanitized JSON
```

Failure paths:

- connect/authentication failure -> sanitized outcome, cleanup `unknown` if
  no browser handle was acquired;
- navigation failure after connection -> cleanup is still attempted;
- overall timeout -> the in-flight operation is cancelled, then cleanup is
  still attempted if a browser handle exists;
- cleanup failure or bounded cleanup timeout -> reported as `cleanup:
  failed`; if the connection test otherwise succeeded, the result becomes
  `cleanup_error`, never a false success.

Timeouts (code constants):

| Phase | Bound |
|---|---|
| Connect | 15 seconds |
| Navigation | 20 seconds |
| Overall connection test | 30 seconds |
| Cleanup / driver stop | 10 seconds |

No retries, fallback, proxies or license-site navigation are implemented.
A temporary Browserless automatic-CAPTCHA test path is enabled; see the
Step 2A note below.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness plus local provider readiness. Always available. No remote call. |
| POST | `/api/providers/test-connection` | Developer-only fixed-target Connection Test. No request body. Registered only when `ENABLE_PROVIDER_CONNECTION_TEST=true`. |
| GET | `/docs`, `/redoc`, `/openapi.json` | FastAPI development documentation (local development only). |

`/`, `/style.css` and `/script.js` continue to serve the unchanged frontend.
The old `POST /api/providers/probe` route is removed and returns 404 in both
flag modes. Unknown API routes return 404, not frontend HTML.

### Health semantics

```json
{
  "status": "ok",
  "browser_provider": "browserless",
  "provider_ready": false
}
```

`provider_ready` is true only when the selected adapter is available and its
required local configuration is present and valid. It does not prove remote
connectivity and does not call Browserless. A configured but remotely
rejected key can still be locally ready; use the Connection Test API (when
enabled) to check the account.

### Connection Test API response

```json
{
  "provider": "browserless",
  "outcome": "success",
  "page_title": "Example Domain",
  "http_status": 200,
  "error_code": null,
  "error_message": null,
  "cleanup": "completed"
}
```

`outcome` is one of `success`, `configuration_error`,
`authentication_error`, `connection_error`, `navigation_error`, `timeout`,
`cleanup_error`, `provider_error`. `cleanup` is one of `not_required`,
`completed`, `failed`, `unknown`, and describes **remote browser session
closure only**. Local Playwright driver shutdown failures are reported as
sanitized WARNING logs and do not change this field. Error messages are fixed,
sanitized messages; raw exceptions, headers, token-bearing URLs and
credentials are never returned or logged.

HTTP mapping:

| Status | Meaning |
|---|---|
| 200 | Probe succeeded and cleanup completed (or was not required). |
| 503 | Missing/invalid local configuration or provider unavailable. |
| 502 | Upstream authentication, connection, navigation, cleanup or provider failure. |
| 504 | Bounded timeout. |

## Phase 4 Step 1 — Excel → website → Texas validation

This step is offline data preparation only. It does not open a browser, call
Browserless, navigate to a website, or claim any license-status outcome.

Pipeline:

1. `backend/excel/parser.py` reads the actual workbook, maps the approved
   headers, normalizes cell text and preserves every source row number.
2. `backend/sites/resolver.py` resolves each row's URL offline. Only the exact
   approved Texas URL is accepted. Missing, malformed, unsafe or unsupported
   URLs become row issues.
3. `backend/sites/texas_board/validator.py` applies Texas search-input rules
   and selects `LICENSE_NUMBER_SEARCH` or `NAME_SEARCH`.
4. `backend/verification_requests.py` returns a `PreparedBatch` with one
   `PreparedRow` per source Excel row.

### Workbook schema

| Website URL | First Name | Last Name | License Number | License Type |
|---|---|---|---|---|
| required | name part 1 | name part 2 | number search | required |

An optional local development workbook is available at
`backend/test_data/phase4_excel_parser_sample.xlsx` for manual execution. It
is ignored by Git and is not required at runtime or application startup; the
parser accepts any caller-provided workbook path. Cell text is trimmed and
whitespace-collapsed; empty cells become `""`. Identifier text and case are
preserved. Numeric Excel cells retain the best available value; leading zeros
already discarded by Excel cannot be recovered.

### Website resolution

Approved URL: `https://txbn.boardsofnursing.org/licenselookup`, accepted with
or without exactly one trailing slash. Both forms normalize to the canonical
URL without the trailing slash.

- Scheme/host case and surrounding whitespace are normalized.
- HTTP downgrades, userinfo, malformed URLs and control characters are invalid.
- Other hosts, lookalikes, subdomains, additional slash variants, arbitrary
  paths, queries, fragments and explicit ports are unsupported.
- The resolver is pure/offline; it never fetches or navigates.
- Ohio is not implemented. Any other site is an `UNSUPPORTED_SITE` row issue.

### Texas validation

- License Type is required for both search methods.
- If a License Number is present, `LICENSE_NUMBER_SEARCH` is preferred and
  requires License Type. A missing type rejects the row; there is no fallback
  to name search.
- Otherwise, `NAME_SEARCH` requires First Name + Last Name + License Type.
- Partial names, missing identifiers, missing URLs and unsupported sites are
  explicit row issues. Every source row is retained in order.
- License Type values are presence-checked only. Dropdown values and
  abbreviations are not assumed to be verified; those belong to Step 2.

### Expected result for the owner-provided workbook

| Row | Status | Method / issue |
|---|---|---|
| 2 | VALID | NAME_SEARCH |
| 3 | VALID | LICENSE_NUMBER_SEARCH |
| 4 | VALID | LICENSE_NUMBER_SEARCH (number priority) |
| 5 | INVALID_SEARCH_INPUT | `missing_last_name` |
| 6 | INVALID_SEARCH_INPUT | `missing_license_type` |
| 7 | MISSING_WEBSITE_URL | `missing_website_url` |
| 8 | UNSUPPORTED_SITE | `unsupported_site` |
| 9 | INVALID_SEARCH_INPUT | `missing_identifiers` |

### Usage

```python
from backend.verification_requests import prepare_texas_search_batch

batch = prepare_texas_search_batch(
    "path/to/caller-provided-workbook.xlsx"
)
for row in batch.rows:
    print(row.source_row_number, row.status, row.search_method, row.issues)
```

The prepared requests are not wired into the API or frontend. No browser,
Browserless or network call is made by this step. The sample workbook path
shown above is an optional local input, not a runtime requirement.

## Phase 4 Step 2A — shared browser execution foundation

Implemented:

- `backend/automation/contract.py` defines a provider-independent
  `BrowserSession` contract with navigation, title/content reads, input fill
  and readback, dropdown selection, click, bounded wait, element presence and
  screenshot operations.
- Browser failures cross the handler boundary as sanitized
  `BrowserAutomationError` values; raw Playwright objects, provider
  credentials and CDP URLs are not exposed.
- The existing provider/method contracts gained `open_session()`. The
  Browserless adapter delegates to the selected CDP method; no second selector
  layer exists.
- The CDP implementation shares one connection/cleanup path between the
  existing diagnostic probe and the new session bridge. The session owns the
  remote browser and local driver, attempts cleanup on every exit, and keeps
  remote cleanup semantics separate from local driver warnings.
- `backend/verification_execution.py` provides a generic sequential
  coordinator. It consumes an existing `PreparedBatch`, opens one session for
  valid rows, passes only validated `TexasSearchRequest` values to a supplied
  `WebsiteHandler`, preserves rejected rows, and leaves website interaction and
  extraction to the handler.

### Temporary CAPTCHA auto-solve testing

This is explicitly temporary and is marked in code as
`temporary- need to remove after testing`:

- Browserless connection URLs include `proxy=residential`,
  `proxyCountry=us`, `proxyLocaleMatch=1`, `emulationOs=windows`,
  `solveCaptchas=true` and `timeout=120000` (the current plan maximum)
  alongside the token. The residential proxy and Windows OS emulation are the
  documented Browserless mitigations for Cloudflare/Turnstile IP-reputation
  and platform/fingerprint failures.
- The CDP connection reuses the existing default context/page.
- A CDP session is created from that page and listens for
  `Browserless.captchaAutoSolved` before handler navigation.
- `BrowserSession.solve_captcha(wait=True)` calls the documented
  `Browserless.solveCaptcha` CDP command with provider auto-detection, which
  covers the site's embedded Turnstile widget. The Texas adapter calls it
  before submitting the search and submits only when the result says the
  challenge was solved or no challenge was found. A reported unsolved
  challenge is returned as `SECURITY_VERIFICATION_REQUIRED`.
- `BrowserSession.wait_for_captcha_solved(timeout_seconds=110.0)` exposes a
  bounded wait for the auto-solve event and checks its `solved` field.
- This is not a production CAPTCHA policy and must be reviewed/removed after
  testing.

Not implemented in Step 2A:

- Texas website adapter, DOM locators, Texas form interaction, official
  result extraction and license-result evidence.
- A real handler is not supplied, so the coordinator has not been invoked as a
  live batch and no official result is claimed.
- Handler failure/continuation and retry policy remains for owner approval.
- No frame interaction was added; that depends on actual website requirements.
- No UI/API integration or Texas search was performed.

A one-off neutral smoke used the actual provider/method selection and common
session interface against `https://example.com/`. Navigation returned HTTP 200
and title `Example Domain`; title/content and the screenshot call succeeded.
The one-off harness then incorrectly called `has_element` after the session
context had closed, which correctly raised `session_closed`; the exact cleanup
enum and screenshot file existence were therefore not printed. The context
exited without a driver-cleanup warning and no local driver remained.
Fill/select/click operations are implemented but not live-validated.

## Tests

Phase 1–3 offline tests use fake Playwright objects and a fake provider; they
do not contact Browserless. Phase 4 Step 1 has no newly added automated test
suite in this branch and is verified manually with a caller-provided workbook.
Step 2A also has no new automated tests; its common session path was exercised
only by the neutral manual smoke described above. The sample workbook at
`backend/test_data/phase4_excel_parser_sample.xlsx` is optional local input
and is ignored by Git.

```bash
python -m unittest discover -s tests -t . -v
```

## Features implemented (frontend)

Refined to an **Excel-only verification workflow** (the approved UI/UX handoff):

- **Light & dark themes** with a header toggle (choice remembered per browser).
- **Verification input — Excel workbook only.** A single `.xlsx` workbook at a
  time (simulated picker); each record in the workbook carries its own official
  licensing website URL and search criteria. Drag-and-drop area, browse
  interaction, and ready/removal of the selected file. (The former website-URL
  field and License No./Name/Excel mode selector were removed.)
- **Running states** — record-by-record progress, a Stop Verification control,
  and a locked workbook (cannot be removed/replaced; Reset unavailable) while a
  run is active.
- **Reset Form** clears the current input; **Clear Session** clears session
  results/history.
- **Live Activity** — current run only (no history selector), empty-state
  placeholder, animated timeline with record-specific website information, and
  hover-reveal scrollbars.
- **Verification Results** — session counters and compact run accordions. One
  run per processed workbook; records of all kinds appear together inside the
  run, and completed runs are preserved as new runs are added. (The License
  Lookup / Detailed Verification pill tabs and the Download Results button were
  removed.)
- **Multi-website run headers** — a run header shows **"Multiple websites"**
  when its records span more than one distinct source host, or the single
  hostname otherwise (never a row count, never an assumed single URL).
- **Record details** (expand "View Details") — neutral detail card with an
  outer surrounding gap on the expanded-row wrapper (no blue accent line or
  blue selected-row background). Covers official source record details (Record
  Found) and claimed-vs-official field-by-field comparison with Match /
  Mismatch / Not Provided / Not on Source, discrepancy highlighting, and a
  comments & discrepancies summary.
- **Outcomes** — Verified, Discrepancy Found, Record Found, Multiple Matches,
  Needs Review (access challenge), Not Found, and technical failure. Technical
  failures and access challenges are presented as *incomplete / needs review*,
  never as an invalid license.
- **Source Evidence** — official website, verification timestamp, Open Official
  Website, View Captured Screenshot (modal), and helper text.

## Demonstrating the UI states

The Start Verification button runs the frontend's clearly-marked sample runs
(the `SCENARIOS` section of `script.js`). It does not call the backend and does
not start a real verification. Attach the sample workbook and start a run;
successive runs rotate through the approved sample scenarios so every populated
state can be reviewed:

| Start # (then repeat) | Sample run | State shown |
|---|---|---|
| 1 | mixed workbook, 3 websites | Discrepancy + Verified + Record Found; expandable comparison and lookup details |
| 2 | name-match workbook | Multiple Matches → Needs Review |
| 3 | access-challenge workbook | Needs Review — access restricted (not invalid) |
| 4 | timeout workbook | Technical failure (not "invalid") |
| 5 | not-found workbook | Record Not Found |

## Scope & limitations

- No license lookup, license-site adapters, comparison engine, database,
  queues, streaming, cancellation, deployment or frontend API wiring.
- The Step 1 Excel → resolver → Texas validation pipeline is offline and is
  not wired into the API, frontend, Browserless verification flow or any
  website automation.
- The Phase 4 sample workbook is optional local input, ignored by Git and not
  required at runtime or startup.
- Step 2A provides a shared browser-session foundation and generic execution
  coordinator, but no Texas website handler, Texas search, official result
  extraction or license verification.
- No actual license lookup or license outcome is performed by Step 1 or
  Step 2A. Temporary Browserless CAPTCHA auto-solve support is enabled only
  for testing and is marked for removal.
- The Connection Test API is developer-only, disabled by default, and must
  not be exposed publicly when enabled.
- The Connection Test API uses a fixed benign target; arbitrary URLs are not
  accepted.
- The Connection Test API is not authentication. When enabled, anyone with
  access can call it and consume Browserless credits.
- The old `POST /api/providers/probe` route was removed and returns 404.
- Only the `cdp` Browserless method is implemented. `bap` and `browserql` are
  future methods and are rejected until implemented.
- The initial CDP endpoint is allowlisted, but Playwright follows WebSocket
  redirects internally; redirect destinations are not independently
  re-validated. See the CDP endpoint security section.
- Cleanup is only reported as observed. If a WebSocket connection fails
  before a browser handle is obtained, remote release cannot be confirmed;
  the result reports `cleanup: unknown`.
- Local Playwright driver shutdown is separate from remote cleanup. It is
  attempted in a `finally` block with the existing 10-second cleanup bound.
  A failure logs exactly one sanitized warning,
  `Local Playwright driver shutdown failed`; a timeout logs exactly one
  sanitized warning, `Local Playwright driver shutdown timed out`. Raw
  exceptions, tokens, authenticated URLs and environment data are not logged.
  The public `cleanup` field continues to describe remote browser closure
  only, so `cleanup: completed` does not guarantee that the local driver
  process exited. A failed or timed-out stop may leave a local driver process;
  the warning does not release it.
- The UI still contains simulated healthcare source values such as
  `RN123456`, `Registered Nurse`, `LPN203755` and `NC Board of Nursing`.
  These are sample/source data, not UI labels, and are not changed in this
  phase.

## Manual live validation

After configuring credentials locally, start normally. The Connection Test
API is disabled by default:

```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
curl -s http://127.0.0.1:8000/api/health
# POST /api/providers/test-connection returns 404 while disabled.
```

For controlled developer testing only, restart the backend with the flag
enabled. The flag is evaluated at startup, so a restart is required:

```bash
ENABLE_PROVIDER_CONNECTION_TEST=true \
  python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
curl -s http://127.0.0.1:8000/api/health
curl -s -X POST http://127.0.0.1:8000/api/providers/test-connection
```

Do not enable or expose the Connection Test API publicly or for routine client
demos. It is not authentication and can consume Browserless credits. The old
`POST /api/providers/probe` route returns 404 in both modes.
