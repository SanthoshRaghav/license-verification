# License Verification — POC

Automated license lookup and verification. A compact, enterprise-style web
interface for verifying professional licenses against official licensing
websites.

> **Prototype.** The UI shows **simulated sample data** for design review.
> Phase 3 adds a provider-neutral backend diagnostic with a Browserless
> adapter. There is still **no live license verification**, no Excel parsing
> and no frontend API wiring. The app opens in a clean empty state.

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
| `BROWSERLESS_ENDPOINT` | No | `wss://production-sfo.browserless.io` | Exact approved CDP WebSocket endpoint. Must use `wss://`, port 443 (implicit or explicit) and the root path; no userinfo, query string or fragment. Do not put a token in this URL. |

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
- Empty path or `/` only.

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

No retries, fallback, CAPTCHA solving, proxies or license-site navigation are
implemented.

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

## Tests

Offline tests use fake Playwright objects and a fake provider; they do not
contact Browserless.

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

- No license lookup, license-site adapters, Excel parsing, comparison engine,
  database, queues, streaming, cancellation, deployment or frontend API
  wiring.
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
