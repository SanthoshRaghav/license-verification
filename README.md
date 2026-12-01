# License Verification — POC

Automated license lookup and verification. A compact, enterprise-style web
interface for verifying professional licenses against official licensing
websites.

> **Prototype / UI only.** This phase is a frontend implementation of the
> approved design. Every result shown is **simulated sample data** for design
> review — there is no backend, no Excel parsing, and no live website
> verification. The app opens in a clean, genuine empty state.

Although the initial POC references healthcare licensing sources, the
application is **profession-neutral**: it verifies any professional license,
not only nurses. Official source values such as *Registered Nurse* or
*Licensed Practical Nurse* are preserved because they are real license types
returned by a source — they are not UI labels.

## Tech stack

- HTML5, CSS3, Vanilla JavaScript only
- No frameworks, no bundlers, no Tailwind, no Node/npm, no TypeScript
- Runs directly on Python's built-in HTTP server — no build step

## Project structure

```
license-verification/
├── frontend/
│   ├── index.html     # app shell / markup
│   ├── style.css       # design system, light + dark themes, responsive
│   └── script.js       # UI behavior + clearly-marked simulated data
├── .gitignore
└── README.md
```

## Run locally

From the project root:

```bash
python3 -m http.server 8000 --directory frontend
```

Then open:

```
http://localhost:8000
```

No `npm install` or build command is required.

## Features implemented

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

## Scope & limitations (this phase)

- No Python backend, FastAPI, Browserless, real Excel parsing, live API calls,
  database, or deployment.
- The Excel "browse file" control attaches a sample workbook; no file is read.
- Download Results exports the current session's simulated runs as JSON, marked
  as sample data.

The JavaScript is intentionally straightforward so backend integration can be
added later (e.g. in Zed Editor): replace the `simulate()` function in
`script.js` with real calls that return the same run-object shape documented
directly above it.
