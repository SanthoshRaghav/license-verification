# License Verification — POC

Automated license lookup and verification. A compact, enterprise-style web
interface for verifying professional licenses against official licensing
websites.

> **Prototype.** The UI shows **simulated sample data** for design review.
> Phase 2 adds a minimal Python backend foundation — static serving,
> configuration and a health endpoint — but there is still **no live website
> verification**, no Excel parsing and no provider integration. The app opens
> in a clean, genuine empty state.

Although the initial POC references healthcare licensing sources, the
application is **profession-neutral**: it verifies any professional license,
not only nurses. Official source values such as *Registered Nurse* or
*Licensed Practical Nurse* are preserved because they are real license types
returned by a source — they are not UI labels.

## Tech stack

- **Frontend:** HTML5, CSS3, Vanilla JavaScript only. No frameworks, no
  bundlers, no Tailwind, no Node/npm, no TypeScript, no build step.
- **Backend (Phase 2):** Python 3.11+, FastAPI, Uvicorn, python-dotenv.
  Serves the frontend and exposes a health endpoint only.

## Project structure

```
license-verification/
├── frontend/
│   ├── index.html      # app shell / markup
│   ├── style.css       # design system, light + dark themes, responsive
│   └── script.js       # UI behavior + clearly-marked simulated data
├── backend/
│   ├── __init__.py
│   ├── main.py         # FastAPI app, health route, static serving
│   ├── config.py       # explicit, file-relative environment loading
│   └── .env.example    # non-secret template (BROWSER_PROVIDER)
├── requirements.txt
├── .gitignore
└── README.md
```

Local-only `backend/.env` and `.venv/` are ignored by Git.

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
```

If port 8000 is occupied, use `--port 8001` instead. No Node/npm or build
command is required. The old frontend-only command
(`python3 -m http.server 8000 --directory frontend`) still works for pure UI
review but does not provide the API.

## Backend configuration

Configuration is loaded explicitly by `backend/config.py`:

- The `.env` path is resolved relative to `config.py` (`backend/.env`), not the
  current working directory.
- Existing process environment variables take precedence over the local file.
- If `BROWSER_PROVIDER` is absent, the documented default is `browserless`.
- Explicit empty values and unsupported provider names raise a clear
  `ConfigurationError` at startup.
- Only `browserless` is recognised in Phase 2. It is **not** implemented:
  no provider code, credentials or browser calls exist yet.

Copy the template if you want a local override:

```bash
cp backend/.env.example backend/.env
```

### Health endpoint

`GET /api/health` returns HTTP 200:

```json
{
  "status": "ok",
  "browser_provider": "browserless",
  "provider_ready": false
}
```

This reports server liveness and configuration only. `provider_ready` is
always `false` in Phase 2 and does **not** mean verification is operational.

## Phase 2 architecture

```
Browser
  |
  | HTTP (one origin, one local server)
  v
+---------------- Python / FastAPI ----------------+
|                                                  |
|  / and existing static assets --> frontend/      |
|  /api/health ------------------> health handler  |
|                                                  |
|  backend/.env --> configuration loader           |
|                   BROWSER_PROVIDER=browserless   |
+--------------------------------------------------+
```

Provider selection, browser adapters, verification logic, Excel parsing and
session lifecycle are **future work (Phase 3+)** and are not implemented.

## Features implemented (frontend)

- **Light & dark themes** with a header toggle (choice remembered per browser).
- **Verification input** — mandatory website URL plus three search methods:
  License No., Name (First/Last), and Excel workbook upload (simulated picker).
- **Running states** — per-method progress indicators, a Stop Verification
  control, and locked inputs while a run is active.
- **Reset Form** clears all inputs back to the empty state.
- **Live Activity** — current run only (no historical run dropdown), with an
  empty-state placeholder, an animated timeline, and subtle hover-reveal
  scrollbars.
- **Verification Results** — session summary counters, pill-shaped segmented
  controls (License Lookup / Detailed Verification), and compact single-line
  run accordions with a globe icon and website hostname. Completed runs are
  preserved as new runs are added within the session.
- **License Lookup** — official source record details; Record Found, Record
  Not Found, Needs Review, and Multiple Matches outcomes.
- **Detailed Verification** — claimed vs. official field-by-field comparison
  with Match / Mismatch / Not Provided / Not on Source states, discrepancy
  highlighting, and a comments & discrepancies summary.
- **Source Evidence** — official website, verification timestamp, Open Official
  Website, View Captured Screenshot (modal), and helper text.
- **Session controls** — Clear Session and (simulated) Download Results.

## Demonstrating the UI states

The default screen is empty. Enter a website URL, pick a method, and start a
verification to populate the session with sample results. Because the data is
simulated, outcomes are chosen deterministically so every state can be
reviewed:

| Method       | Input                                   | Resulting state                         |
|--------------|-----------------------------------------|-----------------------------------------|
| License No.  | any normal value (e.g. `RN123456`)      | Record Found (License Lookup)           |
| License No.  | value containing `000` (e.g. `RN000999`)| Record Not Found                        |
| License No.  | value containing `TIMEOUT`              | Technical failure (not "invalid")       |
| License No.  | value containing `CAPTCHA`              | Needs Review — access restricted        |
| Name         | any First + Last name                   | Multiple Matches → Needs Review         |
| Excel        | attach the sample workbook              | Detailed Verification batch (1 discrepancy) |

Technical failures and access challenges are always presented as *incomplete /
needs review*, never as an invalid license.

## Scope & limitations

- The verification button still runs the frontend's `simulate()` function. It
  does **not** call the backend and does not start a real verification.
- No Browserless/provider calls, real Excel parsing, live API calls, database,
  streaming, cancellation or deployment.
- The Excel "browse file" control attaches a sample workbook; no file is read.
- Download Results exports the current session's simulated runs as JSON, marked
  as sample data.
- Evidence screenshots are placeholders.

The JavaScript is intentionally straightforward so backend integration can be
added later: replace the `simulate()` function in `script.js` with real calls
that return the same run-object shape documented directly above it.
