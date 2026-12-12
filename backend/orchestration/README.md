# Mixed-Engine Orchestration POC — Architecture Reference

> **Status: Phase 4 frontend integration and Phase 5 verification-outcome refinement implemented.**
> The existing static frontend is connected to the orchestration REST/SSE API:
> it uploads a real workbook, starts a run, renders live activity, verification
> results, field comparisons and local session history. The orchestration
> package now resolves one authoritative information-verification outcome per
> record (`VERIFIED`, `RECORD_FOUND`, `DISCREPANCY_FOUND`,
> `NEEDS_HUMAN_REVIEW`, `NO_MATCHING_RECORD` or `INPUT_ERROR`) while preserving
> the acquisition status, post-processing facts, review flag and field
> comparisons. Website validation, Pydoll/Texas execution, PDF cleanup,
> controlled fallback and field-driven results remain intact. The run store is
> local-memory only; the final outcome verifies supplied information, not
> licence standing, eligibility, expiry or active status. This remains an
> experimental POC, not a production implementation.

## 1. Goal and scope

Build a working, extensible **experimental foundation** for evaluating
license-board websites, browser-automation engines and execution methods with
cost, speed and reliability in mind. It is not a production implementation and
does not define production operations, scaling or deployment.

The initial scope is deliberately small:

- process workbook records **sequentially**, one record at a time;
- support one website (the Texas Board of Nursing lookup) and one engine
  method (Pydoll Headful) first;
- support license-number and separate first/last name searches, with an
  optional full-name field for future websites;
- support a default fallback mode and a forced single-engine mode through
  `FORCE_ENGINE`;
- validate each record against resolved website requirements before engine
  selection or browser launch;
- process a successfully downloaded PDF after the browser session is closed;
- extract source fields, normalize input/source values and return field-level
  comparisons plus a structured result;
- accept workbook uploads and explicit Start/Stop through FastAPI;
- stream run-scoped activity and results over one SSE connection per run;
- keep run state in memory for local development only;
- keep adding methods, engines and websites only when explicitly requested.

## 2. Existing repository and orchestration package

The repository already contains a FastAPI entry point, offline Excel parsing, a
prepared-batch pipeline, a sequential batch coordinator, a provider-neutral
browser-session contract, and a Browserless Playwright/CDP implementation. The
Browserless work is an **independent, preserved experiment**. Its code and
documentation must not be modified, relocated or deleted by this work, and its
complete end-to-end license verification should not be assumed validated.

| Area                     | Verified existing baseline                                                              | Status for this POC                                                                                               |
| ------------------------ | --------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Application entry point  | `backend/main.py` (FastAPI, health, static frontend, optional Connection Test API)      | Preserved; orchestration router registered and run manager lifecycle attached                                     |
| Excel input              | `backend/excel/parser.py`, `backend/excel/models.py`                                    | Reused; required columns unchanged, optional verification columns added for the eight target fields and Full Name |
| Batch preparation        | `backend/verification_requests.py` (parser → resolver → Texas validation)               | Inspected; the workflow reuses the existing Texas validator and supports license-number and name modes            |
| Batch execution          | `backend/verification_execution.py` (one shared session for the prepared batch)         | Inspected but unchanged; it opens a Browserless session per batch, so orchestration uses a new sequential loop    |
| Browser contract         | `backend/automation/contract.py` (`BrowserSession`)                                     | Left untouched; the orchestration package has its own minimal contract                                            |
| Browserless experiment   | `backend/providers/browserless/` (selector, adapter, CDP client) and its README section | Preserved as-is; not part of the new orchestration strategy                                                       |
| Texas website automation | `backend/sites/texas_board/validator.py` and `adapter.py`                               | Existing validator reused; orchestrator workflow now handles both license-number and name searches                |
| Engine override          | No existing setting                                                                     | Implemented `FORCE_ENGINE` in `backend/orchestration/.env`, read by `orchestrator.py`                             |
| Post-processing          | No existing PDF parsing/comparison                                                      | Added common pipeline, final information-verification outcome and Texas-specific extractor; licence-standing policy remains pending |
| REST/SSE API             | No orchestration API                                                                    | Added `/api/orchestration` routes and in-memory run/event state; static frontend consumes them same-origin        |
| Orchestration package    | **Did not exist**                                                                       | Implemented at `backend/orchestration/`                                                                           |

The earlier standalone Pydoll experiments were manually removed. Do not
restore them. This design starts a new, isolated Pydoll Headful implementation
inside `backend/orchestration/`.

## 3. Implemented folder structure

The full hostname is normalized with underscores so it is a valid Python
package name.

```text
backend/
├── main.py                       # existing entry point
├── excel/                        # existing input handling
├── verification_execution.py     # existing batch coordinator; unchanged
└── orchestration/
    ├── README.md
    ├── __init__.py
    ├── .env                      # local only, ignored; FORCE_ENGINE
    ├── .env.example              # no secrets; FORCE_ENGINE name only
    ├── orchestrator.py           # central controller
    ├── engine_registry.py        # global ordered engine registry
    ├── contract.py               # common workflow/engine interface
    ├── api.py                    # orchestration REST and SSE routes
    ├── runs.py                   # in-memory run state and event history
    ├── records.py                # shared Excel-row-to-record mapping
    ├── run_local.py              # minimal workbook execution entry point
    ├── downloads/                # ignored local PDF output
    ├── post_processing/
    │   ├── __init__.py
    │   ├── pipeline.py           # common processing coordinator
    │   ├── extractor.py          # generic PDF text extraction
    │   ├── normalizer.py         # conservative input/source normalization
    │   ├── comparator.py         # field-level comparison
    │   └── outcome.py            # final outcome/summary/findings/evidence
    ├── engines/
    │   ├── __init__.py
    │   └── pydoll/
    │       ├── __init__.py
    │       ├── config.py
    │       └── headful/
    │           ├── __init__.py
    │           └── client.py
    └── websites/
        ├── __init__.py           # manual website registry
        └── txbn_boardsofnursing_org/
            ├── __init__.py
            ├── config.py
            ├── validator.py      # pre-engine Texas input requirements
            ├── workflow.py
            ├── extractor.py      # Texas-specific report field mapping
            └── engine_settings/
                ├── __init__.py
                └── pydoll/
                    ├── __init__.py
                    └── headful.py
```

Notes:

- The normalized folder `txbn_boardsofnursing_org` corresponds to
  `https://txbn.boardsofnursing.org/licenselookup`.
- `engines/pydoll/headful/` is the only initial engine method. A Headless
  folder is **not** created now; it is a future independent experiment.
- `post_processing/` is engine-independent and contains only generic PDF text
  extraction, normalization, comparison and coordination. `extractor.py` inside
  the website folder owns Texas labels and layout.
- Browserless CDP, BAP and BrowserQL may get separate implementation folders
  when individually introduced. Browserbase, Botasaurus and other engines are
  future possibilities, not current integrations.
- No placeholder engine, "dummy" implementation or speculative folder should
  be added ahead of a real, pre-validated integration.

## 4. High-level control flow

One record at a time. The implemented vertical slice follows this flow; future
engines and methods remain extension points.

```mermaid
flowchart TD
    U[Excel upload / Start / Stop] -->|REST API| A[FastAPI orchestration endpoints]
    A -->|Multipart workbook| B[Existing Excel parser]
    B -->|Prepared records| RS[Run state and sequential execution]
    RS -->|Next record| O
    subgraph P[Mixed-engine orchestration POC]
        O[Central orchestrator]
        M{Execution mode from FORCE_ENGINE}
        V{Valid record input?}
        R[Global ordered engine registry]
        W[Website workflow and configuration]
        S[Saved validated engine settings]
        C[Common contract / interface]
        E[Engines: Pydoll Headful initially]
        F[Future engines and methods]
        O -->|Resolve configured website| W
        W --> S
        O -->|Read and validate once at batch start| M
        M -->|Empty: default mode| R
        M -->|Engine name: forced mode| R
        O -->|Validate record against website requirements| V
        V -->|Invalid input| IV[INPUT_VALIDATION_ERROR outcome]
        V -->|Valid input| R
        R -->|Select preferred or forced candidate| O
        W --> C
        S -->|Pass selected settings| C
        O -->|Coordinate execution| C
        C --> E
        F -.->|Future extension| C
    end
    E --> X[External license board]
    X --> E
    E -->|PDF artifact or execution outcome| O
    O --> D{Outcome}
    D -->|Eligible technical failure| Q{Forced mode?}
    Q -->|Yes| H[Human review outcome]
    Q -->|No| Z{Alternatives remain?}
    Z -->|Yes| O
    Z -->|No| H
    D -->|No match| T[Return structured result]
    D -->|PDF downloaded| C1[Close browser and cleanup]
    D -->|Ambiguity, access restriction, unknown site, missing configuration or exhausted alternatives| H
    C1 --> F1
    subgraph PP[Common post-processing pipeline]
        F1[Extract PDF text]
        F2[Website-specific field extraction]
        F3[Normalize input and source]
        F4[Compare fields]
        F5[Structured result and pending verdict]
        F1 --> F2
        F2 --> F3
        F3 --> F4
        F4 --> F5
    end
    B -.->|Original record| F3
    F1 -->|Extraction failure| H
    F2 -->|Ambiguous source| H
    F4 -->|Mismatch, missing source or uncertain| H
    F5 --> T
    T --> N[Continue next record / finish batch]
    H --> N
    IV --> N
    N -->|More records| RS
    RS --> S[Run-scoped SSE event stream]
    O -. Activity events .-> S
    E -. Activity events .-> S
    F5 -. Activity/result events .-> S
    T -. verification_result .-> S
    S --> L[Static frontend: Live Activity and Results]
    A -->|Snapshot / final summary| U
```

Dotted edges mark a future extension point and the original input flowing into
normalization; solid edges are the intended runtime path. The **common contract
is a Python interface** used by workflows and engines — it is not a separate
runtime service, queue or process.

The browser session is closed before the post-processing pipeline starts. PDF
text extraction, website field extraction, normalization and comparison never
run while a browser session is open. A post-processing failure returns a review
result and never reopens the browser or triggers engine fallback. The common
pipeline is engine-independent; the website extractor is selected from the
resolved website configuration, not the engine name.

The FastAPI orchestration layer owns in-memory run state and per-run SSE
history. Upload parses but does not start; Start runs the existing orchestrator
asynchronously; Stop is cooperative at the next record boundary. SSE subscribers
receive only their run's activity and structured results, with replay from a
sequence cursor. Snapshot and SSE use a public result representation that omits
absolute server paths and raw PDF text.

At batch start the orchestrator reads `FORCE_ENGINE` **once** and fixes the
execution mode for every record. An empty value selects default orchestration;
an engine name selects forced mode and runs every record on that engine only.
The engine name is validated against the global registry before the batch
starts, and an invalid or unregistered name produces a configuration error
instead of starting execution.

Before registry selection or engine launch, the orchestrator calls the resolved
website's validation function. Invalid records return `INPUT_VALIDATION_ERROR`,
open no browser, perform no website request, no PDF/post-processing and no
engine fallback, then continue the batch with the next record.

After data collection the browser is closed, including on failure. The
downloaded PDF is processed only after cleanup; extraction, normalization and
comparison run outside the browser. Session cleanup is still attempted on every
exit path.

Human review is an **outcome value** in this POC. No review queue, database or
background worker is required now.

## 5. Component responsibilities

| Component                                            | Responsibility                                                                                                                                                                                                                                                                                                                                                                                                              |
| ---------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `orchestrator.py`                                    | Central controller for one record and the batch mode: read and validate `FORCE_ENGINE` once at batch start, resolve the configured website, run website input validation before engine selection, load the preferred or forced engine and its saved settings, execute the workflow, apply fallback only in default mode, close the browser, run post-processing only for a successful PDF, and return a normalized outcome. |
| `engine_registry.py`                                 | Global, ordered registry of implemented engines. The preferred validated engine is selected first in default mode, regardless of its position in the registry. Also validates a forced engine name.                                                                                                                                                                                                                         |
| `contract.py`                                        | Common code interface between website workflows and engines, plus normalized record/outcome/validation types. Records carry search fields and optional comparison fields; the interface covers navigation, interaction, waits, text reads, form values, security verification and downloads.                                                                                                                                |
| `run_local.py`                                       | Minimal local entry point that reads a workbook, creates records and runs the sequential orchestrator.                                                                                                                                                                                                                                                                                                                      |
| `records.py`                                         | Shared mapping from parsed Excel rows to orchestration records; used by the CLI and API.                                                                                                                                                                                                                                                                                                                                    |
| `api.py`                                             | FastAPI upload/start/stop/snapshot/SSE routes under `/api/orchestration`; multipart handling, upload limit and sanitized HTTP errors.                                                                                                                                                                                                                                                                                       |
| `runs.py`                                            | In-memory run lifecycle, single-active-run coordination, per-run event history, replay, heartbeat and SSE framing.                                                                                                                                                                                                                                                                                                          |
| `engines/pydoll/config.py`                           | Pydoll engine defaults and connection/runtime settings, separate from secrets and website settings.                                                                                                                                                                                                                                                                                                                         |
| `engines/pydoll/headful/client.py`                   | Pydoll Headful execution: launch Chrome, implement the common browser operations, download the report PDF, and guarantee browser cleanup on success and failure.                                                                                                                                                                                                                                                            |
| `websites/<host>/config.py`                          | Website identity, preferred engine, enabled/compatible alternatives, references to saved settings, the website-specific report extractor, supported comparison fields and pre-engine validator. No duplicate global fallback order.                                                                                                                                                                                         |
| `websites/<host>/validator.py`                       | Website-specific input requirements checked before engine selection. It may reuse existing offline validators and mappings.                                                                                                                                                                                                                                                                                                 |
| `websites/<host>/workflow.py`                        | Website-specific workflow: navigation, selectors, license-number and name search steps, result-count classification and report/download handling.                                                                                                                                                                                                                                                                           |
| `websites/<host>/extractor.py`                       | Website-specific report labels/layout parsing into the shared source model. It does not import an engine or perform comparisons.                                                                                                                                                                                                                                                                                            |
| `websites/<host>/engine_settings/<engine>/<mode>.py` | Saved, pre-validated settings for that website on a specific engine and execution mode (timeouts, pacing, downloads, flags).                                                                                                                                                                                                                                                                                                |
| `post_processing/extractor.py`                       | Engine-independent PDF text extraction using `pypdf`; reports missing, empty, corrupt, encrypted and textless PDFs.                                                                                                                                                                                                                                                                                                         |
| `post_processing/normalizer.py`                      | Conservative whitespace/case normalization while preserving identifiers, leading zeros and meaningful characters.                                                                                                                                                                                                                                                                                                           |
| `post_processing/comparator.py`                      | Field-level comparison of supplied Excel inputs against extracted source fields, with match/mismatch/missing/not-supplied/uncertain outcomes.                                                                                                                                                                                                                                                                               |
| `post_processing/pipeline.py`                        | Coordinates PDF extraction, website mapping, normalization and comparison; returns a structured post-processing result without engine SDK imports.                                                                                                                                                                                                                                                                          |
| `post_processing/outcome.py`                         | Common final-outcome resolver, comparison summary, concise findings and source-evidence builder; no engine, selector, FastAPI or SSE imports.                                                                                                                                                                                                                                                                                 |

`backend/main.py` registers the orchestration router and holds the app-level
run manager in `app.state`; its lifespan cancels any outstanding active run and
awaits cleanup on shutdown. There is intentionally **no separate decider,
discovery module, fallback module or utility layer**. The orchestrator performs
the small amount of decision logic directly, and the registry supplies engine
order. Keep the code readable and avoid premature abstraction.

### Search-mode selection and Texas input mapping

- Excel keeps the existing required columns and adds an optional `Full Name`
  column for future websites.
- There is no explicit Excel search-mode column.
- The existing rule is preserved: when a License Number is present,
  `LICENSE_NUMBER_SEARCH` wins, even if names are also present. A missing
  License Type rejects the row rather than falling back to name search.
  Otherwise, complete First Name + Last Name selects `NAME_SEARCH`. License
  Type is required for both modes.
- Texas requires separate first and last names. A full-name-only row returns
  `INPUT_VALIDATION_ERROR` before engine selection; no first/last split is
  invented.
- If Full Name and separate first/last names are both present, Texas uses the
  separate first and last names and ignores the full name.
- Texas name fields map to `#LicenseSearch_NameSearchInput_FirstName`,
  `#LicenseSearch_NameSearchInput_LastName` and
  `#LicenseSearch_NameSearchInput_LicenseTypeId`. License-number fields keep
  their existing mapping.
- Optional verification fields such as status, dates, compact status and name
  on license do not change search-mode selection. They are comparison inputs
  only.
- Name matching is exact on first name, last name and license type. There is no
  fuzzy matching, ranking or disambiguation.

### Pre-engine website input validation

The orchestrator resolves the website and calls its validation function before
engine registry selection or browser launch.

Texas rules:

- License-number search requires License Number and License Type.
- Name search requires First Name, Last Name and License Type.
- Missing, empty or whitespace-only mandatory values are invalid.
- License Type must be a supported Texas option, using the existing label/value
  mapping. The numeric values already accepted by the mapping remain valid.
- No new license-number format restrictions were added. Text identifiers keep
  meaningful leading zeros.
- Full Name alone does not replace First Name and Last Name.
- When both names and a License Number are supplied, the existing rule selects
  license-number search. There is no unresolved selection ambiguity.
- Optional comparison fields such as status, dates, compact status and name on
  license are not required for search.

Invalid records return `INPUT_VALIDATION_ERROR` with field-specific issues.
They do not launch Chrome, connect to a browser, make a website request,
download a PDF, invoke post-processing or trigger fallback. The batch continues
with the next row. Validation applies in both default and forced-engine modes;
the batch-level `FORCE_ENGINE` validation still happens first.

## 6. Execution modes, engine selection and fallback

Selection and fallback are **runtime-driven**; configuration preparation is
manual and pre-validated. `FORCE_ENGINE` is read once at batch start and
applies only to this orchestration POC. The selected mode remains fixed for
every record in the batch.

### 6.1 Default orchestration mode (`FORCE_ENGINE` empty)

1. Resolve the record's website from configuration. Unknown or unsupported
   websites are reported for manual review instead of being guessed.
2. Run the resolved website's input validation. Invalid input returns
   `INPUT_VALIDATION_ERROR` for that record without engine selection.
3. Load the website's preferred, validated engine and its saved settings.
   Saved settings are reused; they are not regenerated at runtime.
4. Select the preferred engine **first**, irrespective of its position in the
   global registry.
5. On an **eligible technical failure** (for example, a browser crash or
   provider connectivity failure), continue with the remaining validated
   engines using the global registry order, excluding engines already attempted
   for that record. Only enabled, compatible, pre-validated alternatives for
   that website are considered.
6. Stop at the first **completed verification outcome**. Do not keep trying
   engines after a completed search, including a valid no-match.

This preserves the existing controlled fallback strategy.

### 6.2 Forced engine mode (`FORCE_ENGINE` set)

- Run the same pre-engine website input validation. Invalid records return
  `INPUT_VALIDATION_ERROR` and no fallback or browser launch is attempted.
- Execute all incoming valid verification records using only the named engine.
- Do not switch to another engine, regardless of the execution outcome.
- Use the existing validated website-specific settings for the selected engine.
- If the selected engine fails, or does not have a supported configuration for
  the website, return the appropriate outcome for human review.
- Do not dynamically generate missing configurations.
- This mode is intended for controlled engine evaluation; default orchestration
  remains the standard fallback path.

### 6.3 Validation and consistency

- An empty `FORCE_ENGINE` value selects default orchestration.
- The engine name is validated against `engine_registry.py` **before** batch
  execution starts.
- An invalid or unregistered engine name produces a configuration error; no
  records execute.
- The execution mode is fixed for the whole batch. There is no per-record mode
  switching or runtime preference update.

The current registry contains only Pydoll Headful. In default mode there is no
alternative engine available yet, so a technical failure after Pydoll is
reported for human review. Forced Pydoll mode was live-validated and does not
attempt fallback.

Website configuration declares what is available for that site, but must not
maintain a second global fallback array. Ordering lives in
`engine_registry.py`.

There is no automatic website discovery, settings generation, runtime folder
creation or automatic preferred-engine update. Unknown websites or unsupported
engine/website combinations are reported for manual review; onboarding
automation is deferred.

Fallback is a way to fix website access issues, CAPTCHA, rate limits or
other issues. If a site blocks automated access, stop and report it for human
review. A valid no-match is a completed search outcome, not an engine failure.
Ambiguous identity or conflicting data also goes to review. Exact failure
classifications and retry details can evolve with the implementation and owner
approval; this document does not lock them.

## 7. Contract and separation rules

- Simplicity first: prefer readable working code and straightforward file
  organization. No premature optimization, unnecessary reuse/utility
  abstractions or speculative infrastructure.
- The contract should define only what website workflows and engines genuinely
  need to exchange. Extend it when a real integration requires it.
- Reuse existing interfaces where suitable (for example, the existing
  `BrowserSession` operations for Browserless-style engines), but do not force
  fundamentally different engine capabilities into identical low-level
  operations.
- No mandatory Adapter layer or Adapter Pattern. Add an intermediate interface
  elsewhere only when there is a concrete need.
- Engine implementation stays independent of website-specific workflows,
  selectors, license mappings, timeouts, download behavior and permitted
  request pacing.
- Website-specific settings live in that website's folder and are organized by
  engine and execution method/mode as needed.
- Methods and modes can be isolated for experiments. The initial method is
  **Pydoll Headful**. Pydoll Headless is a future independent experiment and
  must not be scaffolded now.
- Post-processing is independent of Pydoll and all engine SDKs. The common
  pipeline accepts a PDF artifact and a website extractor; it does not inspect
  the engine name.
- Website-specific report labels, layouts and field mapping stay in that
  website's `extractor.py`. The common reader only returns raw PDF text.
- Website input requirements are exposed through the website configuration and
  validation function. The orchestrator calls that function before engine
  selection; there is no central collection of website-specific rules.
- Activity and record callbacks are transport-neutral. The run manager adds
  run IDs, sequence numbers, timestamps and SSE framing; engines, workflows and
  post-processing do not import FastAPI or transport code.
- The final outcome resolver is a common post-processing helper. It consumes
  acquisition status and comparison facts without importing engines, selectors,
  HTTP or SSE, and it never influences fallback.
- The result model is serializable and does not include raw PDF text. A
  post-processing failure is a review outcome, never an engine failure or a
  reason to reopen the browser or trigger fallback.
- PDF download, browser cleanup, text-based PDF extraction and field-level
  comparison are implemented and validated for the Texas slice. A final
  information-verification outcome is implemented. Other websites, OCR,
  licence-standing/expiry/eligibility policy and active-status policy are not
  implemented.

## 8. Configuration and secrets

Central orchestration configuration:

- `backend/orchestration/.env` — local secrets/settings only, ignored by Git.
- `backend/orchestration/.env.example` — variable **names** and safe
  documentation only, never real secrets.

Central orchestration variable:

| Variable       | Location                     | Default | Meaning                                                                                                                          |
| -------------- | ---------------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `FORCE_ENGINE` | `backend/orchestration/.env` | empty   | Empty selects default orchestration. An engine name selects forced single-engine mode and must match the global engine registry. |

```dotenv
# Empty: Default orchestration mode
# Engine name: Forced engine mode
FORCE_ENGINE=
```

`FORCE_ENGINE` is documented with an empty value in `.env.example`. Keep actual
values in `.env` only. It is handled by `orchestrator.py` at batch start and
applies exclusively to this orchestration POC.

Rules:

- Load orchestration configuration **explicitly once** through a small loader;
  avoid scattered implicit environment reads. This includes reading the
  execution mode once per batch.
- Keep actual secrets out of version control, logs, error messages and
  evidence artifacts.
- Do not require credentials for engines that are not being used.
- Keep engine defaults and website settings separate from secrets.
- The existing `backend/.env` and Browserless-specific configuration stay in
  place. Migration is not part of this design task.
- Pydoll does not require a paid provider API key for local execution.

## 9. Outcome and result model

Each record returns a serializable `VerificationOutcome`. The existing
`status` field remains the browser/workflow outcome; `post_processing` carries
technical pipeline facts; `verification_status` remains a legacy interim field;
and `verification_outcome` is the authoritative information-verification
result.

| Outcome status                 | Meaning                                                                                    | Behavior                                                                                     |
| ------------------------------ | ------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| `PDF_DOWNLOADED`               | One matching record was found and a valid, non-empty PDF was downloaded.                   | Close browser, run post-processing, return structured result.                                |
| `NO_MATCH`                     | The search completed successfully but no matching license record was found.                | Continue the batch; no PDF pipeline.                                                         |
| `INPUT_VALIDATION_ERROR`       | The resolved website's pre-engine input requirements are not met.                          | Field errors returned; no engine, browser, PDF, post-processing or fallback; continue batch. |
| `AMBIGUOUS_RESULT`             | More than one record was returned, so the report target cannot be selected safely.         | Human review; no PDF pipeline.                                                               |
| `TECHNICAL_FAILURE`            | An engine or workflow technical failure occurred, or eligible alternatives were exhausted. | Human review; default mode may retry another engine first.                                   |
| `REVIEW_REQUIRED`              | Security verification or an unconfirmed result state needs human review.                   | Human review; no PDF pipeline.                                                               |
| `UNSUPPORTED_WEBSITE`          | The URL does not match a manually configured website.                                      | Report and continue the next record.                                                         |
| `MISSING_ENGINE_CONFIGURATION` | No validated settings exist for the selected engine and website.                           | Human review; no configuration is generated at runtime.                                      |
| `CONFIGURATION_ERROR`          | `FORCE_ENGINE` is invalid or not registered.                                               | Stop before batch execution.                                                                 |

`status` is an acquisition/workflow status. It is **not** the final verdict.
`verification_status` remains the legacy/interim business state for backwards
compatibility. The authoritative field for future UI mapping is
`verification_outcome`.

### Final verification outcome

A common resolver in `post_processing/outcome.py` derives one final outcome for
every record, including early validation, unsupported-website, configuration
and technical-failure paths. It does not import a browser engine, website
selector, FastAPI or SSE code and does not participate in fallback decisions.

| Final outcome        | Meaning                                                                                         | Review |
| -------------------- | ----------------------------------------------------------------------------------------------- | ------ |
| `VERIFIED`           | Unique confirmed source record; comparison completed; at least one additional claimed field was supplied; every supplied field matched. | false  |
| `RECORD_FOUND`       | Unique confirmed source record; comparison completed; only search criteria were supplied and all matched. | false  |
| `DISCREPANCY_FOUND`  | At least one confirmed field mismatch, including when missing/uncertain fields coexist.          | true   |
| `NEEDS_HUMAN_REVIEW` | No mismatch but missing/uncertain source data, or ambiguous/unsupported/technical/post-processing review. | true   |
| `NO_MATCHING_RECORD` | Explicit no-matching-record result.                                                              | false  |
| `INPUT_ERROR`        | Workbook record failed website validation before engine execution.                               | false  |

The final outcome verifies **supplied information**, not licence standing,
eligibility, active status, expiry or disciplinary policy. A source value of
`Delinquent` can match a supplied `Delinquent` and produce `VERIFIED` under
this information-verification policy; the source status remains a separate
fact. A `PDF_DOWNLOADED` acquisition status or `MATCH` comparison never by
itself proves a licence is active or legally valid.

### Search criteria and comparison scope

`search_criteria`, `comparison_fields_supplied` and `comparison_scope` make the
comparison basis explicit:

- `search_criteria` comes from the resolved website's actual validator. Texas
  license-number search uses `license_number` and `license_type`; Texas name
  search uses `first_name`, `last_name` and `license_type`.
- `comparison_fields_supplied` lists every non-empty comparable workbook field,
  including search fields.
- `comparison_scope` is `LOOKUP_ONLY` when all supplied fields are search
  criteria, `COMPARISON` when at least one additional claimed field was
  supplied, and `UNKNOWN` when no successful comparison basis exists.

A record with only search criteria and all matches is `RECORD_FOUND`, never
`VERIFIED`. An unsupported supplied comparison field produces
`MISSING_SOURCE`, not a silent success.

### Name-search result-count rules

The workflow uses the site's reported `Showing N individuals` total as the
authoritative count. It does not assume a single record from the number of
rendered cards.

| Reported total | Rendered result                         | Outcome                        |
| -------------- | --------------------------------------- | ------------------------------ |
| `0`            | No cards, or explicit no-match message  | `NO_MATCH`; no PDF             |
| `1`            | One card matching first, last and type  | Proceed to View Report and PDF |
| `1`            | One card inconsistent or count mismatch | `REVIEW_REQUIRED`; no PDF      |
| `> 1`          | Any                                     | `AMBIGUOUS_RESULT`; no PDF     |
| Unavailable    | Any                                     | `REVIEW_REQUIRED`; no PDF      |

`NO_MATCH`, `AMBIGUOUS_RESULT` and review outcomes are record outcomes, not
engine failures; they do not trigger engine fallback or enter the PDF pipeline.

### Supported Texas fields and Excel columns

The Texas extractor maps the actual report labels to these fields:

| Canonical field           | Optional Excel column                  | Present in actual PDF | Extracted | Compared when supplied                      |
| ------------------------- | -------------------------------------- | --------------------- | --------- | ------------------------------------------- |
| `name_on_license`         | `Name on License`                      | Yes                   | Yes       | Yes                                         |
| `license_type`            | `License Type` required for search     | Yes                   | Yes       | Yes                                         |
| `license_number`          | `License Number` optional search input | Yes                   | Yes       | Yes                                         |
| `license_status`          | `License Status`                       | Yes                   | Yes       | Yes                                         |
| `original_issue_date`     | `Original Issue Date`                  | Yes                   | Yes       | Yes                                         |
| `current_issue_date`      | `Current Issue Date`                   | **No**                | No        | Supplying it yields `MISSING_SOURCE` review |
| `current_expiration_date` | `Current Expiration Date`              | Yes                   | Yes       | Yes                                         |
| `compact_status`          | `Compact Status`                       | Yes                   | Yes       | Yes                                         |

The actual PDF has no Current Issue Date column or separate value. The Texas
extractor supports an explicitly labelled `Current Issue Date` value if one is
present; multiple conflicting labels return review. The extractor also
preserves source-only facts: `full_name`, `first_name`, `middle_name`,
`last_name` and `ncsbn_id`. First name, last name and full name remain optional
verification inputs.

**Input-driven comparison**

- Only verification fields supplied in the Excel record can influence review.
- Supported fields that are blank are returned as informational `NOT_SUPPLIED`
  entries; they are not mismatches.
- A supplied field that the resolved website does not declare supported becomes
  `MISSING_SOURCE` with an explanatory note and review.
- Dates are normalized to ISO dates. Excel date cells, `MM/DD/YYYY` and
  `YYYY-MM-DD` strings are supported; unparseable dates return `UNCERTAIN`.
- `N/A` is preserved as a literal value and is not treated as blank.
- Text identifiers preserve leading zeros. Numeric Excel cells cannot recover
  leading zeros already discarded by Excel; this is documented as an input
  limitation rather than guessed.
- License status, expiration and compact values are compared field-by-field but
  do not create an approval, rejection or active-license verdict.

**Conservative name comparison**

`full_name` and `name_on_license` use a common canonical form that converts a
single `SURNAME, GIVEN NAMES` comma to `GIVEN NAMES SURNAME`, normalizes case
and whitespace, and removes surrounding periods/commas. This makes
`John Wesley Smith` and `SMITH, JOHN WESLEY` match. It does not:

- sort tokens or use fuzzy/nickname matching;
- equate an initial with a full middle name;
- ignore a missing middle name;
- discard suffixes or reorder them;
- merge genuinely different tokens.

Multiple commas, suffixes in ambiguous positions, initials versus full names,
missing middle names and genuinely different names remain `UNCERTAIN` and
review. Raw supplied/source values are preserved in the comparison. First and
last-name comparisons remain exact after case/whitespace normalization, and
this canonicalization is never used to widen Texas website searches.

### Post-processing status

| `PostProcessingStatus`     | Meaning                                                                        |
| -------------------------- | ------------------------------------------------------------------------------ |
| `COMPLETED`                | PDF text extracted, website fields mapped, normalization/comparison completed. |
| `PDF_EXTRACTION_FAILED`    | Missing, empty, corrupt, encrypted, unreadable or textless PDF; review.        |
| `SOURCE_EXTRACTION_FAILED` | Texas report labels/table rows were missing, unparseable or ambiguous; review. |
| `COMPARISON_FAILED`        | Normalization or field comparison failed; review.                              |
| `PIPELINE_FAILED`          | Unexpected common-pipeline failure; review.                                    |
| `NOT_APPLICABLE`           | No successful PDF artifact was available.                                      |

A post-processing failure keeps the browser outcome `PDF_DOWNLOADED` but sets
`verification_status` to `REVIEW_REQUIRED`. It does not reopen the browser,
retry the engine or trigger fallback.

### Field comparison outcomes

| `ComparisonOutcome` | Meaning                                                                                                           |
| ------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `MATCH`             | Normalized supplied input equals the extracted source value.                                                      |
| `MISMATCH`          | Both values are present and normalized values differ.                                                             |
| `MISSING_SOURCE`    | Input is present but the source did not provide the field, or the resolved website does not declare it supported. |
| `NOT_SUPPLIED`      | Optional input field was not supplied; this is not a mismatch.                                                    |
| `UNCERTAIN`         | Comparison needs an owner-approved policy, such as full-name variation.                                           |

### Legacy `verification_status`

`VerificationStatus` is retained for existing consumers. `verification_outcome`
is authoritative for the final information-verification result.

| `VerificationStatus`       | Meaning                                                                                       |
| -------------------------- | --------------------------------------------------------------------------------------------- |
| `NOT_APPLICABLE`           | No successful PDF/post-processing result for this record.                                     |
| `BUSINESS_VERDICT_PENDING` | Legacy interim value for a completed technical comparison.                                    |
| `REVIEW_REQUIRED`          | Legacy interim value for a mismatch, missing/uncertain field or post-processing failure.       |

`PDF_DOWNLOADED` and `MATCH` do **not** establish that a license is active,
valid, current or acceptable. Licence standing, expiry, disciplinary and
eligibility policies remain outside this information-verification scope.

### Result shape

`VerificationOutcome.as_dict()` includes the row identifier, website ID,
submitted `website_url`, a workbook `input_record` echo, engine, acquisition
status, PDF path, duration, post-processing status, extracted source fields,
field comparisons, legacy verification status, review reason, validation
errors, final `verification_outcome`, search/comparison metadata,
`comparison_summary`, structured `findings` and `source_evidence`. Raw PDF text
is never included.

`website_url` and `input_record` are populated for every record-level outcome,
including invalid, unsupported, no-match, ambiguous, technical-failure and
PDF-downloaded rows. They do not require a browser session. They are input
echoes only: the submitted URL is not evidence that a website was visited, and
empty fields are preserved as empty strings rather than fabricated defaults.
The public serializer still removes absolute `pdf_path` values.

Input-validation records do not run an engine or post-processing:

```json
{
  "status": "INPUT_VALIDATION_ERROR",
  "message": "Record has invalid source data.",
  "source_row_number": 2,
  "website_id": "txbn_boardsofnursing_org",
  "website_url": "https://txbn.boardsofnursing.org/licenselookup",
  "input_record": {
    "first_name": "",
    "last_name": "",
    "full_name": "",
    "name_on_license": "",
    "license_number": "640336",
    "license_type": "",
    "license_status": "",
    "original_issue_date": "",
    "current_issue_date": "",
    "current_expiration_date": "",
    "compact_status": ""
  },
  "validation_errors": [
    {
      "field": "license_type",
      "code": "missing_license_type",
      "message": "License Type is required."
    }
  ],
  "review_required": false,
  "verification_status": "NOT_APPLICABLE",
  "verification_outcome": "INPUT_ERROR",
  "search_criteria": [],
  "comparison_fields_supplied": ["license_number"],
  "comparison_scope": "UNKNOWN",
  "comparison_summary": null,
  "findings": [
    {
      "code": "input_validation_error",
      "field": "license_type",
      "supplied": "",
      "source": "",
      "message": "License Type is required."
    }
  ],
  "source_evidence": {
    "authority": "Texas Board of Nursing",
    "website_id": "txbn_boardsofnursing_org",
    "official_url": "https://txbn.boardsofnursing.org/licenselookup",
    "submitted_url": "https://txbn.boardsofnursing.org/licenselookup",
    "visited": false,
    "retrieved_at": null,
    "completed_at": "<utc>",
    "source_fields_available": false,
    "pdf_available": false,
    "pdf_filename": null
  }
}
```

```json
{
  "status": "PDF_DOWNLOADED",
  "post_processing": {
    "status": "COMPLETED",
    "source_fields": { "license_number": "<source>", "license_type": "<source>" },
    "comparisons": [
      {
        "field": "license_number",
        "supplied": "<input>",
        "source": "<source>",
        "outcome": "MATCH",
        "note": ""
      }
    ],
    "review_required": false
  },
  "verification_status": "BUSINESS_VERDICT_PENDING",
  "review_reason": "<legacy policy text>",
  "verification_outcome": "RECORD_FOUND",
  "search_criteria": ["license_number", "license_type"],
  "comparison_fields_supplied": ["license_number", "license_type"],
  "comparison_scope": "LOOKUP_ONLY",
  "comparison_summary": {
    "compared": 2,
    "matched": 2,
    "mismatched": 0,
    "not_supplied": 9,
    "missing_source": 0,
    "uncertain": 0
  },
  "findings": [],
  "source_evidence": {
    "authority": "Texas Board of Nursing",
    "website_id": "txbn_boardsofnursing_org",
    "official_url": "https://txbn.boardsofnursing.org/licenselookup",
    "submitted_url": "https://txbn.boardsofnursing.org/licenselookup",
    "visited": true,
    "retrieved_at": "<utc>",
    "completed_at": "<utc>",
    "source_fields_available": true,
    "pdf_available": true,
    "pdf_filename": "<safe-name>.pdf"
  }
}
```

A record with an additional supplied comparison field and all matching values
returns `VERIFIED`. A confirmed mismatch returns `DISCREPANCY_FOUND`. Missing
or uncertain fields without a mismatch return `NEEDS_HUMAN_REVIEW`. No-match
returns `NO_MATCHING_RECORD`; validation failure returns `INPUT_ERROR`.

### Comparison summary, findings and source evidence

- `comparison_summary` is `null` when no comparison list exists. Otherwise
  `compared` is the number of supplied field entries evaluated, including
  missing-source and uncertain entries; `not_supplied` is informational.
- A successful outcome requires every supplied comparable field to appear as an
  evaluated entry. Empty, all-`NOT_SUPPLIED` or incomplete comparison lists are
  review, never `VERIFIED`/`RECORD_FOUND`.
- `findings` contains only concise business findings: confirmed mismatches,
  meaningful missing/uncertain fields, and review/input/no-match reasons. It
  excludes `NOT_SUPPLIED`, PDF-retrieval messages and owner-policy boilerplate.
  Technical activity remains in the SSE `activity_log`.
- `source_evidence.authority` and `official_url` come from approved website
  configuration, never the workbook host. `submitted_url` is separate.
  `visited` is true only when the workflow observed the official source;
  `retrieved_at` is the actual source/PDF retrieval time; `completed_at` is the
  per-record outcome completion time. Invalid, unsupported and failed paths use
  false/unknown/null rather than fabricated facts.
- `pdf_filename`/`pdf_available` remain safe artifact metadata. No absolute
  path, screenshot, PDF-serving endpoint or arbitrary URL fetch is added.

The POC does not implement a review queue, database, retries across process
restarts or production monitoring.

## 10. REST API and SSE

The API lives in `api.py`; `backend/main.py` registers the router and owns the
in-memory `RunManager` in `app.state`. This is a local development API: it has no
authentication and no new CORS policy. Run IDs isolate state but are not an
authentication mechanism.

### Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/orchestration/runs` | Upload one `.xlsx` workbook as multipart field `file`, parse/prepare records and create a `READY` run. Does not start execution. |
| `POST` | `/api/orchestration/runs/{run_id}/start` | Start the existing sequential orchestrator asynchronously. Returns promptly. |
| `GET` | `/api/orchestration/runs/{run_id}` | Snapshot of status, counts, structured results and replay cursor. |
| `GET` | `/api/orchestration/runs/{run_id}/events` | Run-scoped SSE stream for activity, results and terminal batch event. |
| `POST` | `/api/orchestration/runs/{run_id}/stop` | Cooperative stop at the next record boundary. |

Upload limits and errors:

- Multipart uploads use `python-multipart==0.0.34`, declared in `requirements.txt`.
- `.xlsx` only, maximum 10 MB.
- Missing file: `422`; empty/malformed workbook or unsupported extension: `400`; over-size: `413`.
- Invalid `FORCE_ENGINE` is rejected before a run is created (`400`).
- The uploaded filename is never used as a filesystem path; a safe temporary
  directory is used and removed after parsing.
- Upload creates records only. It never launches a browser.

### Run lifecycle

`READY -> RUNNING -> COMPLETED`, with `STOP_REQUESTED` / `STOPPED` for a user
stop and `FAILED` for a run-level fatal error.

- `FORCE_ENGINE` is read and validated once at upload and stored as the run's
  configuration snapshot. Start uses that snapshot.
- Only one active execution run is supported. A conflicting Start returns
  `409`; duplicate Start on a terminal run also returns `409`.
- Start returns `202` with `RUNNING` before the batch finishes.
- Stop on `READY` marks the run `STOPPED` with all records unprocessed. Stop on
  `RUNNING` requests cooperative stop; the current record finishes and cleans
  up, then no new record starts.
- Run state is in memory. Server restart loses runs and events. Multiple server
  workers are not supported by this design.
- Application shutdown cancels an outstanding task and waits for browser
  cleanup to be attempted.

### SSE event contract

One stream per run. Named events carry JSON data with common `run_id`,
`sequence` and UTC `timestamp` fields.

| Event | Meaning |
| --- | --- |
| `activity_log` | Progress milestone with `stage` and `message`; `source_row_number` when applicable. |
| `verification_result` | One terminal record outcome with `source_row_number` and the full public `result`. |
| `batch_completed` | Normal terminal summary, including input-validation and record status counts. |
| `batch_stopped` | Cooperative stop summary with processed and unprocessed counts. |
| `batch_failed` | Run-level fatal failure, distinct from record-level failures. |

Activity stages are emitted only when reached, including `run_started`,
`record_started`, `website_resolved`, `input_validation_passed` or
`input_validation_failed`, `engine_selected`, `browser_session_opened`,
`website_opened`, `search_mode_selected`, `search_submitted`,
`search_result_identified`, `report_opened`, `pdf_downloaded`,
`browser_cleanup_completed`, `post_processing_started`,
`pdf_extraction_completed`, `source_fields_extracted`,
`normalization_completed`, `comparison_completed`, `post_processing_completed`,
`record_outcome` and `batch_finished`.

The public result removes absolute `pdf_path` and adds `pdf_filename` and
`pdf_available`. Raw PDF text is never included. It also includes the final
`verification_outcome`, search/comparison metadata, comparison summary,
findings and source evidence. The same `_public_result()` serializer is used by
SSE `verification_result` events and REST snapshots.

Example redacted wire sequence:

```text
id: 1
event: activity_log
data: {"run_id":"<run>","sequence":1,"timestamp":"<utc>","stage":"run_started","message":"Run started."}

id: 2
event: verification_result
data: {"run_id":"<run>","sequence":2,"timestamp":"<utc>","source_row_number":2,"result":{"status":"INPUT_VALIDATION_ERROR","validation_errors":[{"field":"license_type","code":"missing_license_type","message":"License Type is required."}]}}

id: 3
event: batch_completed
data: {"run_id":"<run>","sequence":3,"timestamp":"<utc>","status":"COMPLETED","summary":{"record_count":4,"processed_count":4,"unprocessed_count":0,"status_counts":{"INPUT_VALIDATION_ERROR":2,"PDF_DOWNLOADED":1,"UNSUPPORTED_WEBSITE":1},"review_required_count":1,"input_validation_error_count":2,"pdf_downloaded_count":1,"verification_outcome_counts":{"VERIFIED":0,"RECORD_FOUND":0,"DISCREPANCY_FOUND":0,"NEEDS_HUMAN_REVIEW":1,"NO_MATCHING_RECORD":0,"INPUT_ERROR":2},"successful_count":0,"discrepancy_count":0,"needs_human_review_count":1}}
```

The stream sets `text/event-stream`, no-cache headers, disables proxy buffering
where supported, and sends `: keep-alive` comments after 15 seconds without
events. A terminal event is delivered before the stream closes.

### Replay, reconnect and snapshot

- `Last-Event-ID` header or `?after=N` resumes after event sequence `N`.
  `Last-Event-ID` takes precedence when both are present.
- Events are retained in per-run memory. A late subscriber receives the full
  retained history, including the terminal event, then the stream closes.
- A client disconnect does not cancel the verification task. Reconnecting reads
  only events; it never re-executes records.
- Events are isolated per run. Unknown run IDs return `404`.
- The snapshot endpoint is the recovery path; it returns current results and
  `last_event_id`, not a second live stream.

Snapshot shape includes `run_id`, `status`, `mode`, `record_count`,
`processed_count`, `unprocessed_count`, `status_counts`,
`review_required_count`, `input_validation_error_count`,
`pdf_downloaded_count`, `verification_outcome_counts`, `successful_count`,
`discrepancy_count`, `needs_human_review_count`, `results`, timestamps,
`last_event_id` and `events_url`. The terminal `batch_completed`,
`batch_stopped` and `batch_failed` summaries use the same summary builder, so
these count fields agree with the snapshot.

`successful_count` is `VERIFIED + RECORD_FOUND`. `discrepancy_count` counts
only records whose final outcome is `DISCREPANCY_FOUND`, not mismatch fields.
`needs_human_review_count` counts only `NEEDS_HUMAN_REVIEW`. These three
outcome counters are mutually exclusive; a `DISCREPANCY_FOUND` record is not
also counted as Needs Human Review. `INPUT_ERROR` and `NO_MATCHING_RECORD`
count as processed but not successful, discrepancy or review.

`review_required_count` remains an independent internal count of every record
with the `review_required` flag. It is not the Needs Human Review card and can
be larger because discrepancies also require review.

### Frontend integration

`backend/main.py` mounts `frontend/` at `/`, so the static frontend and the API
share an origin. No CORS policy or separate frontend server was added.

The frontend (`frontend/index.html`, `frontend/script.js`,
`frontend/style.css`) uses the existing vanilla-JS structure and design:

- a real hidden `.xlsx` input plus drag/drop; extension, non-empty and 10 MB
  checks; real filename/size; removal and reselection;
- On Start only, upload via `FormData` field `file`, create the local run from
  the `201 READY` snapshot, open one `EventSource`, then call Start;
- named SSE listeners for `activity_log`, `verification_result`,
  `batch_completed`, `batch_stopped` and `batch_failed`; the stream closes on a
  terminal event;
- native `EventSource` reconnect (server supports `Last-Event-ID`) plus a
  snapshot reconciliation path on error or terminal outcome; duplicate
  sequences and duplicate result rows are rejected;
- result rows and detail panels are rendered from the public `result` shape,
  including `input_record`, `website_url`, validation errors, review reason,
  source fields and all five comparison outcomes;
- outcome labels never turn `PDF_DOWNLOADED` or `MATCH` into a license
  approval; `BUSINESS_VERDICT_PENDING` is shown as pending;
- local page-session history for completed, stopped and failed runs; Reset
  clears the current input only and Clear Session clears local history only.
  Neither cancels backend execution;
- no screenshot modal, screenshot control or PDF link exists. `pdf_filename`
  is shown as an artifact reference only.

Counters are derived from the authoritative `verification_outcome` across the
session: `Processed` counts every unique record outcome, `Successful` counts
`VERIFIED + RECORD_FOUND`, `Discrepancies` counts `DISCREPANCY_FOUND` only,
and `Needs Human Review` counts `NEEDS_HUMAN_REVIEW` only. The three outcome
categories are mutually exclusive; `NO_MATCHING_RECORD` and `INPUT_ERROR`
count only toward Processed. The same rules drive the session summary cards and
each run-header counter. The independent `review_required` flag is preserved
for backend/API semantics but is not used for the Needs Human Review card.

The current frontend consumes the authoritative `verification_outcome`,
comparison metadata, findings, evidence and summary counts. The legacy
`status`/`verification_status` fields remain available for compatibility.

Known frontend limitations: run history is not persisted across a page reload;
there is no run-list or delete endpoint; PDF viewing/download is deferred; an
`EventSource` cannot set a custom header, so the initial connection uses
`?after=` and native reconnect uses `Last-Event-ID`.

### Local startup and curl validation

```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

UPLOAD=$(curl -s -F "file=@records.xlsx" \
  http://127.0.0.1:8000/api/orchestration/runs)
RUN_ID=$(printf '%s' "$UPLOAD" | python -c \
  'import json,sys; print(json.load(sys.stdin)["run_id"])')

curl -s -X POST \
  "http://127.0.0.1:8000/api/orchestration/runs/$RUN_ID/start"

curl -s -N \
  "http://127.0.0.1:8000/api/orchestration/runs/$RUN_ID/events"

curl -s \
  "http://127.0.0.1:8000/api/orchestration/runs/$RUN_ID"
```

A future frontend should open one `EventSource` per run, route `activity_log`
to Activity Logs, route `verification_result` to Results, and close on
`batch_completed`, `batch_stopped` or `batch_failed`. It can use the snapshot
endpoint after reconnect. Do not expose this unauthenticated local API publicly.

## 11. Initial website and live validation

Initial website: `https://txbn.boardsofnursing.org/licenselookup`, represented
as `websites/txbn_boardsofnursing_org/`.

Live validation was performed on 2026-12-12 using:

- Pydoll `3.0.1` from the existing virtual environment;
- Google Chrome `158.0.8127.108` on macOS, Headful mode;
- pypdf `7.3.1` for text-based PDF extraction.

**License-number regression**

- License `640336`, type `RN`, produced `PDF_DOWNLOADED` through the new
  workflow in the Phase 1B mixed batch (9.25s).
- The same record was validated in Phase 1 and remains part of the regression
  evidence.
- Downloaded PDFs are `%PDF-1.4`, non-empty and 38,236–38,245 bytes.
- The report page opened, the download dialog selected
  `Download full report with documents`, and the PDF downloaded.

**Name-search live validation**

- `JOHN SMITH` with type `RN` returned a reported total of **15** records
  (8 cards rendered), producing `AMBIGUOUS_RESULT` in 8.10s. No PDF was
  downloaded and no fallback was attempted.
- A synthetic no-match name (first `ZZZQ`, last `QQQZ`, type `RN`) produced
  `NO_MATCH` in 8.45s after the site explicitly reported zero results. No PDF
  was downloaded.
- Forced Pydoll mode with the same `JOHN SMITH` / `RN` name search produced
  `AMBIGUOUS_RESULT` in 7.02s, with no PDF and no engine switching.
- Forced Pydoll mode with the license-number record produced `PDF_DOWNLOADED`
  in 11.32s, confirming the refactored download path under forced selection.
- The default mixed batch continued correctly from the multiple-result review
  to a valid license-number PDF, then to a name no-match, then to an unsupported
  website.
- Full-name-only and partial-name inputs were validated locally and return
  `REVIEW_REQUIRED` from the workflow before website navigation. The
  single-match, multiple, no-match and uncertain-count branches were also
  exercised locally with a fake session.
- **Single-match name live PDF test is pending.** No approved public
  single-match name case was available: `JOHN SMITH` / `RN` returns 15 records,
  and using the known middle name as part of the first-name field returned no
  match. The shared View Report → modal → download path is validated by the
  license-number regression, but a live name-search PDF is not claimed.

**Phase 2 post-processing live validation**

- One minimal live license-number run used license `640336`, type `RN`, through
  the real Excel → orchestrator → Pydoll workflow.
- The live run completed in 24.32s and produced a 38,244-byte `%PDF-1.4` PDF.
- The log order was: PDF downloaded → browser cleanup completed → browser
  session closed → PDF extraction → source fields → normalization → comparison
  → final result.
- PDF extraction read 1 page and 1,589 characters. The Texas extractor mapped
  name components, license number, license type, status, issue/expiration dates,
  compact status and NCSBN ID.
- All supplied fields matched; optional full name was `NOT_SUPPLIED`;
  `verification_status` was `BUSINESS_VERDICT_PENDING`. No final approval or
  license-validity claim was made.

**Phase 2 offline post-processing validation**

- The retained real Texas sample produced confirmed fields and a successful
  match comparison with no browser open.
- Deliberate mismatch, missing-source, not-supplied and full-name-uncertain
  cases produced the expected field outcomes and review flags.
- Missing, empty, corrupt, encrypted and textless PDFs returned clear
  `PDF_EXTRACTION_FAILED` review results.
- Ambiguous or missing Texas source sections returned
  `SOURCE_EXTRACTION_FAILED` review results.
- The structured outcome serialized to JSON without raw PDF text.
- Multiple, no-match and review browser outcomes do not enter the PDF pipeline;
  this was verified by code path and retained Phase 1B evidence. No new live
  name searches were generated for Phase 2.

**Phase 2B field-driven validation**

- The live all-fields Excel record included name on license, license type,
  license number, status, original issue date, current expiration date and
  compact status; Current Issue Date was blank because it is absent from the
  PDF.
- The live run completed in 11.35s and produced a 38,241-byte PDF.
- Browser cleanup completed before PDF extraction and comparison.
- All supplied fields matched; `current_issue_date` and full name were
  `NOT_SUPPLIED`; `verification_status` was `BUSINESS_VERDICT_PENDING`.
- Offline all-fields and subset records confirmed that only supplied fields
  influence review and that all extracted source facts remain available.
- Supplying `current_issue_date` produced `MISSING_SOURCE` review because the
  actual PDF does not contain that value.
- Deliberate status, original issue date, expiration date and compact status
  mismatches produced field-level `MISMATCH` and review.
- Excel date cells normalized to ISO and matched `MM/DD/YYYY` source dates;
  `N/A` was preserved and matched; blank optional values stayed `NOT_SUPPLIED`.
- Text license numbers preserved leading zeros. Numeric Excel cells did not,
  which is documented as an input limitation.
- An invalid date string produced `UNCERTAIN`. A supplied field outside a test
  website's declared support set produced `MISSING_SOURCE` review.
- Synthetic report text with an explicit `Current Issue Date` label was
  extracted; multiple inconsistent labels were rejected as ambiguous.
- Existing license-number and name-search selection rules remain unchanged.

**Phase 2C pre-engine validation**

- A mixed default batch produced:
  - row 2, missing License Type: `INPUT_VALIDATION_ERROR` in 0.00s, no engine;
  - row 3, valid License Number + License Type: `PDF_DOWNLOADED` in 24.19s
    with successful post-processing;
  - row 4, whitespace-only First/Last Name: `INPUT_VALIDATION_ERROR`, no engine;
  - row 5, unsupported website: `UNSUPPORTED_WEBSITE`;
  - row 6, unsupported License Type: `INPUT_VALIDATION_ERROR`, no engine.
- The valid row continued in order after the invalid row, and the later
  invalid rows continued the batch.
- Offline validation confirmed:
  - valid license-number, name and combined inputs pass;
  - combined name + license inputs preserve the license-number-first rule;
  - missing/whitespace first or last names fail with field-specific issues;
  - missing or unsupported License Type fails for both search paths;
  - full-name-only input fails with first/last-name requirements;
  - leading-zero license identifiers pass without new format restrictions;
  - optional comparison fields omitted do not block search;
  - default and forced-mode invalid records make zero engine calls;
  - `INPUT_VALIDATION_ERROR` serializes with `validation_errors` and does not
    enter post-processing.
- No live requests were made for invalid inputs. The single live valid row
  confirms the existing PDF/post-processing path remains intact.

**Phase 3 REST/SSE validation**

Offline validation used the actual FastAPI app through `TestClient`:

- Upload returned `201 READY` with the expected record count.
- Start returned `202 RUNNING` without waiting for the batch.
- Invalid-only runs produced `activity_log` and `verification_result` events,
  then one `batch_completed`; no engine, browser, PDF or post-processing stages
  were emitted for invalid rows.
- Duplicate Start, Start after terminal, Stop after terminal and unknown runs
  returned `409` or `404` as appropriate.
- Missing, wrong-extension, malformed and over-10-MB uploads returned
  `422`, `400`, `400` and `413`.
- Invalid `FORCE_ENGINE` was rejected with `400` before run creation; valid
  forced mode was stored and reflected in the snapshot.
- Event replay from `Last-Event-ID` started at the following sequence and
  delivered the terminal event without re-executing records.
- Late subscription replayed retained history and closed after the terminal.
- Controlled fake execution validated cooperative Stop (`STOPPED`, current
  record completed, remaining records unprocessed), conflicting Start (`409`),
  run-level `batch_failed`, heartbeat comments, monotonic IDs, cross-run
  isolation and client-disconnect continuation.
- Snapshot counts matched SSE result counts and terminal summaries.

Live validation used the actual `uvicorn` server and `curl`:

- A mixed workbook contained invalid, valid, invalid and unsupported rows.
- SSE was connected before Start; Start returned `202 RUNNING` promptly.
- A status request during execution returned `RUNNING` with 1 of 4 processed.
- The stream delivered 39 events with contiguous IDs 1–39: 34 `activity_log`,
  4 `verification_result` and 1 `batch_completed`.
- Record order and outcomes were row 2 `INPUT_VALIDATION_ERROR`, row 3
  `PDF_DOWNLOADED`, row 4 `INPUT_VALIDATION_ERROR`, row 5
  `UNSUPPORTED_WEBSITE`.
- Row 3 completed in 11.308s; browser cleanup was logged before
  post-processing; PDF extraction read 1 page / 1,589 characters.
- The live PDF was 38,240 bytes, `%PDF-1.4`, one page.
- Terminal summary and snapshot agreed: 4 processed, 0 unprocessed,
  2 input-validation errors, 1 PDF and 1 unsupported-website review.
- Invalid rows emitted only `record_started`, `website_resolved`,
  `input_validation_failed` and `record_outcome`; no engine, browser, PDF or
  post-processing stages.
- Public result events/snapshot included `pdf_filename` and `pdf_available`,
  not absolute `pdf_path`; raw PDF text was absent.

**Browser cleanup and configuration**

- Browser cleanup completed after every executed record, including review and
  no-match outcomes, and before post-processing began for the live Phase 2,
  Phase 2B, Phase 2C and Phase 3 valid-record runs.
- Unsupported websites returned `UNSUPPORTED_WEBSITE` without starting a
  browser. An invalid `FORCE_ENGINE` value returned a configuration error before
  execution.
- Forced/default engine selection code was unchanged in Phase 2. Prior Phase 1B
  forced-mode evidence remains valid; post-processing is engine-independent.

Pydoll Headless, Linux cloud/virtual-display execution, OCR and NCSBN ID search
remain unvalidated. The existing Browserless Playwright/CDP work is a separate
preserved experiment; preserve it, and do not assume its end-to-end license
verification was fully validated.

## 12. Implementation roadmap

1. **Done.** Minimal orchestration foundation, common contract, engine
   registry, validated `FORCE_ENGINE` mode selection and normalized outcomes.
2. **Done.** Pydoll Headful plus the Texas license-number and name workflows,
   manually configured settings, live search, result-count classification,
   matching and PDF download (single-match name live PDF pending).
3. **Done.** Sequential workbook execution, default and forced modes, mixed
   search modes, unsupported-site handling, no-match handling, cleanup and
   review outcomes.
4. **Done (Phase 2).** Common PDF extraction, Texas field extraction,
   conservative normalization, field-level comparison and structured result.
   Browser cleanup precedes processing; post-processing failures return review.
5. **Done (Phase 2B).** All eight target Texas fields are optional Excel inputs;
   comparison is input-driven and limited to supplied fields. Current Issue Date
   is absent from the actual PDF and is represented as missing.
6. **Done (Phase 2C).** Website-specific input validation runs before engine
   selection; invalid records return `INPUT_VALIDATION_ERROR` without opening a
   browser or entering post-processing.
7. **Done (Phase 3).** FastAPI upload/start/stop/snapshot routes, in-memory run
   state, run-scoped SSE with replay and terminal summaries, and live/offline
   API validation.
8. **Done (Phase 4).** Static frontend integration via the same-origin REST/SSE
   API, with real upload, live activity, dynamic results/details and session
   history.
9. **Done (Phase 5).** Authoritative information-verification outcome,
   conservative name comparison, search/comparison scope metadata, structured
   findings, source evidence and consistent outcome summary counts.
10. **Next.** Introduce additional methods, modes, engines and websites
    individually, only when explicitly requested. Pre-validate combinations
    before enabling fallback, and compare runtime, cost and reliability before
    choosing preferred engines.

## 13. Local execution

Run from the repository root:

```bash
python -m backend.orchestration.run_local --workbook path/to/records.xlsx
```

Force Pydoll for every record:

```bash
FORCE_ENGINE=pydoll python -m backend.orchestration.run_local --workbook path/to/records.xlsx
```

The workbook uses the existing `Records` sheet schema documented in the root
README. Optional comparison columns are `Full Name`, `Name on License`,
`License Status`, `Original Issue Date`, `Current Issue Date`,
`Current Expiration Date` and `Compact Status`. Blank cells are not supplied;
`N/A` remains a literal value. Excel date cells are converted to ISO date
strings. Text license numbers preserve leading zeros; numeric Excel cells
cannot recover leading zeros already discarded by Excel.

The orchestration `.env` is local and ignored; `.env.example` contains the
variable names only. Pydoll does not require a paid provider API key. PDF
extraction uses `pypdf==7.3.1`, declared in `requirements.txt`.

Downloaded reports are stored under:

```text
backend/orchestration/downloads/<website-id>/<unique-run-id>/
```

The unique run directory prevents overwriting a previous report. The
`downloads/` directory is ignored by Git.

The CLI remains functional. The runner prints `INPUT_VALIDATION_ERROR` rows with
field/code/message details and continues the batch. After a successful PDF
download it prints the post-processing status, field-level outcomes and overall
verification status. It does not print supplied or source field values to the
console. Offline PDF processing uses the same pipeline and opens no browser.

REST/SSE startup and curl commands are documented in Section 10.

## 14. Known limitations

- There is no explicit Excel search-mode column. A supplied License Number
  selects license-number search; otherwise complete First/Last Name selects
  name search. A record with neither is invalid.
- Invalid records return `INPUT_VALIDATION_ERROR` with field-specific issues.
  They are not browser failures or human-review business outcomes and do not
  launch a browser, enter post-processing or trigger fallback.
- Name search is implemented, but a live single-match name PDF test is pending.
  No approved public single-match name case was available; multiple-result and
  no-match name paths were validated live. The shared report/download path is
  validated by the license-number regression.
- NCSBN ID search is not implemented and returns human review.
- Multiple name results are intentionally sent to review. There is no fuzzy
  matching, ranking or disambiguation for choosing a record.
- The result count relies on the site's reported `Showing N individuals` total.
  If that count is missing or inconsistent with rendered cards, the outcome is
  review.
- A `Full Name` column is recognized for future websites, but Texas requires
  separate first and last names for search. Full-name-only rows return
  `INPUT_VALIDATION_ERROR`.
- Current Issue Date is absent from the actual Texas PDF. Supplying it returns
  `MISSING_SOURCE` review rather than inventing or substituting another date.
- Supported date inputs are Excel date cells, `MM/DD/YYYY` and `YYYY-MM-DD`.
  Other date text returns `UNCERTAIN`.
- Text license numbers preserve leading zeros; numeric Excel cells may already
  have lost them. The parser does not guess or reinsert zeros.
- `N/A` is treated as a literal value, not as blank.
- Only the Texas website and Pydoll Headful are implemented. There is no
  alternative engine yet, so default fallback cannot switch engines.
- The existing `verification_execution.py` batch coordinator is not reused
  because it opens one Browserless session for the whole batch. The new local
  runner uses the existing Excel parser and Texas input validator instead.
- PDF processing is text-based only. Scanned/image-only PDFs require OCR, which
  is not implemented; textless PDFs return review.
- The Texas extractor assumes the current one-report layout with one
  unambiguous license row. Multiple sections/rows or unparseable labels return
  review.
- The final outcome is information-verification only. It does not determine
  licence standing, active status, expiry, disciplinary action, compact
  eligibility or eligibility to practise. Those policies remain outside this
  scope.
- License status, dates and compact status are compared field-by-field when
  supplied. A matching `Delinquent` status can produce `VERIFIED` under the
  information-verification policy; the source status remains a separate fact.
- `full_name` and `name_on_license` use conservative surname-comma/order
  canonicalization. Ambiguous initials, missing middle names, suffixes and
  genuinely different names remain `UNCERTAIN`; first/last names remain exact.
  This canonicalization is not used to widen website searches.
- `source_evidence.visited` and `retrieved_at` reflect observed workflow facts.
  Invalid, unsupported and failed paths use false/unknown/null; no timestamp or
  official URL is fabricated. There is still no screenshot capture or
  PDF-serving endpoint.
- The result model includes extracted source fields and comparisons for API/SSE
  use, but raw PDF text is intentionally excluded.
- Run state and SSE history are in memory. Server restart loses runs and
  events; multiple server workers are not supported.
- Only one execution run may be active at a time. Conflicting Start is rejected.
- The API has no authentication and no new CORS policy. It is local-development
  only; run IDs are not an authentication mechanism. Do not expose it publicly.
- `FORCE_ENGINE` is snapshotted at upload. Changing the environment requires a
  new upload/run.
- Event history is unbounded per run within the process. There is no persistent
  history, database, queue or Redis.
- There is no PDF-serving endpoint and no screenshot capture. The integrated
  frontend renders retrieval status only; PDF viewing/download remains
  deferred. There is no WebSocket integration.
- Frontend run history is page-session only. Reload recovery is deferred
  because there is no run-list or delete endpoint; local storage is not used
  for nurse records.
- Structured results include source fields and comparisons rendered by the
  integrated UI; activity logs avoid license-holder details and raw document
  text.
- Headful execution was validated on macOS. Headless and Linux
  cloud/virtual-display execution remain unvalidated.
- Texas site selectors and the report layout were verified on 2026-12-12 and
  may change.
- Turnstile depends on IP reputation and the site's challenge. If the
  documented click helper cannot obtain a token, the outcome is human review.
- Only the owner-provided public record plus synthetic no-match input was used
  for live validation; no bulk crawling was performed.
- Old generated downloads were removed manually during this phase; no automatic
  retention/deletion policy exists.
- The root README still describes earlier phases and does not list the optional
  verification columns or the orchestration API; this README is authoritative
  for the orchestration slice.
- Phase 2C live validation used default mode. Forced-mode invalid records were
  verified with a zero-engine-call offline spy; valid forced-mode behavior
  retains prior Phase 1B live evidence.
- Phase 3 live validation used the actual FastAPI/uvicorn server and default
  mode. Forced-mode API lifecycle was verified offline with the invalid-only
  workbook; valid forced execution retains prior evidence.
- SSE replay and Stop/run-level failure were validated through the real FastAPI
  app with controlled fixtures; no new live browser runs were used for those
  cases.
- Phase 5 outcome refinement was validated with offline unit/API tests and a
  local retained PDF artifact where available. No new live website verification
  was performed; the retained-PDF test is skipped when that ignored local
  artifact is absent.

## 15. Out of scope

Keep the following outside the initial scope:

- WebSocket integration, production authentication and persistent frontend
  run history;
- persistent run history, database-triggered execution and queues;
- multi-worker or parallel run execution;
- OCR for scanned or image-only PDFs;
- PDF serving, screenshots and browser recordings;
- new engines, Headless mode and new websites;
- production monitoring and alerting;
- concurrency and scaling;
- automatic website discovery or configuration generation;
- automatic onboarding of new websites;
- adaptive or self-updating engine preferences;
- infrastructure changes and deployment design;
- automatic migration of existing environment configuration.

Removing or deprecating an unsuccessful experimental implementation happens
only after evaluation and explicit approval.
