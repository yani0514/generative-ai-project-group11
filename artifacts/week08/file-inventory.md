# Week 8 file inventory

Paths are relative to the repository root. Each row gives the purpose of the retained changes.

## Project and application

| Files | Purpose |
| --- | --- |
| `DECISIONS.md` | Records the architecture carried forward, measured fault outcomes, gate decisions, and check-in findings. |
| `pyproject.toml` | Declares the assembled application’s SDK and runtime dependencies for editable installation. |
| `artifacts/traces.jsonl` | Appends unattended application requests to the historical trace stream used by the evaluation harness. |
| `app/run.py` | Replaces the retrieval-only command with the official stages, request and batch CLI. Retains the named-subject public preview. |
| `app/pipeline.py` | Connects retrieval, routing, extraction, planning, tool calls, recovery, approval and one outer trace per request. |
| `app/stub.py` | Provides the skeleton’s stage markers for status reporting and trace metadata. |
| `app/extractor.py` | Carries forward the Week 2 request schema, validation and chosen zero-shot prompt. |
| `app/routes.py` | Supplies the Week 3 route definitions, classifier prompt and specialist prompts. |
| `app/router.py` | Classifies requests, applies routing policy and runs the selected specialist. |
| `app/agent.py` | Runs the bounded Week 4 tool loop and returns its usage and outcomes to the outer application trace. |
| `app/tools.py` | Exposes the Week 4 search and arithmetic tools through the application registry. |
| `app/handbook.py` | Provides the synthetic handbook sources used by those tools. |
| `app/agents.py` | Adapts the Week 5 planner to the municipal tools and retains the deliberate reviewer pass-through. |
| `app/memory.py` | Reuses the Week 6 store and selects public-only retrieval for the unauthenticated CLI. |
| `app/mcp_server.py` | Exposes the authenticated MCP catalog and checks resident ownership on private operations. |
| `app/faults.py` | Makes the supplied fault classes and harness importable from the application package. |
| `app/retry.py` | Applies the measured retry and fallback policy in application calls and exposes their remaining time budget. |
| `app/approval.py` | Shares operator input, approval deadlines, verdict validation and decision auditing across the two graphs. |
| `app/graph.py` | Implements the application’s SQLite-backed approval and records the local submission decision. |
| `app/vision.py` | Retains the Week 9 vision stub and its callable interface. |
| `app/checks.py` | Retains the Week 9 validation and triage stubs and their callable interfaces. |
| `tests/test_application.py` | Checks request tracing, recovery, authorization failures, gate handling and unsupported batch input. |
| `tests/test_application_stages.py` | Checks the planner, tool-loop response handling, public/private separation and cross-server MCP authorization. |

## Week 8 lab implementation

| Files | Purpose |
| --- | --- |
| `labs/week08/interrupt_smoke_test.py` | Allows an isolated SQLite path and resets it before opening a connection on Windows. |
| `labs/week08/starter/01_survive.py` | Observes the unhandled tools once per fault and saves paired matrices with attempts, elapsed time, drafts and verdicts. |
| `labs/week08/starter/retry.py` | Classifies faults and implements bounded retries, jitter, validated fallback, deadline propagation and recovery spans. |
| `labs/week08/starter/tools.py` | Supports importing the unchanged offline tools from the package and from the standalone drivers. |
| `labs/week08/starter/graph.py` | Implements handbook retrieval, fee validation, partial drafts and the persistent submission gate. |
| `labs/week08/starter/02_gate.py` | Runs the separate-process pause/resume experiment and exports the decision evidence. |
| `labs/week08/starter/03_telemetry.py` | Exports a single local SDK trace from an actual retry, fallback and resumed gate. |
| `labs/week08/starter/requirements.txt` | Declares the OpenTelemetry SDK needed to reproduce the standalone trace. |
| `labs/week08/tests/test_recovery.py` | Exercises transient and permanent errors, backoff, elapsed budgets, fallback, drift and empty evidence. |
| `labs/week08/tests/test_gate.py` | Checks separate-process decisions, edits, timeout and the externally visible side effect. |
| `labs/week08/tests/side_effect_probe.py` | Runs the disposable duplicate-write experiment without placing such a write in the normal gate. |

## Fault and assembly evidence

| Files | Purpose |
| --- | --- |
| `artifacts/week08_faults_baseline.json` | Stores the eight original one-attempt observations, raw values, injections and scorer results. |
| `artifacts/week08_faults_hardened.json` | Stores the eight hardened observations, including backoff, fallback, validation, drafts and verdicts. |
| `artifacts/week08/baseline.txt`<br>`artifacts/week08/hardened.txt` | Retain the two terminal runs and matrix checksums. The baseline transcript also preserves the untouched starter failure. |
| `artifacts/week08/baseline_traces.jsonl`<br>`artifacts/week08/hardened_traces.jsonl` | Keep each configuration’s eight typed experiment traces separate from application requests. |
| `artifacts/week08/environment_smoke.txt` | Records dependency versions, the compatibility check and the SDK smoke outcomes. |
| `artifacts/week08/reference/traces.jsonl` | Preserves the untouched all-stub skeleton’s single heating-request refusal. |
| `artifacts/week08/assembly/week02_extract.txt`<br>`artifacts/week08/assembly/week03_route.txt`<br>`artifacts/week08/assembly/week04_tools.txt`<br>`artifacts/week08/assembly/week05_plan.txt` | Show the progressive extraction, routing, tool-loop and planning checks against the local models. |
| `artifacts/week08/assembly/week06_mcp.txt`<br>`artifacts/week08/assembly/week06_memory.txt`<br>`artifacts/week08/assembly/week07_retrieval.txt` | Show the MCP server, public memory interface and the selected Week 7 retrieval in the assembled application. |
| `artifacts/week08/assembly/assembled_stages.txt`<br>`artifacts/week08/assembly/assembled_request.txt`<br>`artifacts/week08/assembly/assembled_verify.txt`<br>`artifacts/week08/assembly/assembly_tests.txt` | Record the Part A stage list, representative request, contract verifier and integration tests before Week 8 recovery. |
| `artifacts/week08/assembly/artifacts/traces.jsonl` | Retains the intermediate application requests independently of the final evaluation stream. |

## Approval and integrated application evidence

| Files | Purpose |
| --- | --- |
| `artifacts/week08/gate/approve.txt`<br>`artifacts/week08/gate/approve.json`<br>`artifacts/week08/gate/reject.txt`<br>`artifacts/week08/gate/reject.json` | Pair the standalone cross-process approval and rejection transcripts with their durable decision exports. |
| `artifacts/week08/gate/edit.txt`<br>`artifacts/week08/gate/edit.json` | Preserve the separate-process edit, original arguments and arguments submitted. |
| `artifacts/week08/gate/timeout.txt`<br>`artifacts/week08/gate/timeout.json` | Show the expired lab approval and the recorded decision to withhold submission. |
| `artifacts/week08/gate/application_timeouts.txt` | Compares the application’s actual open-input timeout with its immediate unattended default. |
| `artifacts/week08/gate/duplicate.txt`<br>`artifacts/week08/gate/duplicate.json` | Compare the external write count with the single contribution visible in checkpoint state. |
| `artifacts/week08/telemetry.json` | Contains the OpenTelemetry spans and their common trace ID for retry, fallback and approval. |
| `artifacts/week08/application/approve/terminal.txt`<br>`artifacts/week08/application/approve/result.json`<br>`artifacts/week08/application/approve/artifacts/traces.jsonl` | Capture the approved application request, local submission and its single trace. |
| `artifacts/week08/application/reject/terminal.txt`<br>`artifacts/week08/application/reject/result.json`<br>`artifacts/week08/application/reject/artifacts/traces.jsonl` | Capture the rejected application request, withheld submission and its single trace. |
| `artifacts/week08/application/small_batch/goldset.json` | Defines the three-case smoke batch used before running the project gold set. |
| `artifacts/week08/application/small_batch/terminal.txt`<br>`artifacts/week08/application/small_batch/result.json`<br>`artifacts/week08/application/small_batch/artifacts/traces.jsonl` | Record the small unattended batch output, outcome counts, gate verdicts and per-request traces. |
| `artifacts/week08/application/full_batch/terminal.txt`<br>`artifacts/week08/application/full_batch/result.json` | Capture the official unattended batch command, measured duration, outcome counts and trace readback against the project’s gold set. |

## Regression and handover evidence

| Files | Purpose |
| --- | --- |
| `artifacts/week08/regressions/week04.txt`<br>`artifacts/week08/regressions/week06.txt`<br>`artifacts/week08/regressions/week07.txt` | Record the Week 4, Week 6 and Week 7 regression suites. |
| `artifacts/week08/regressions/week06_smoke.txt`<br>`artifacts/week08/regressions/week08_smoke.txt` | Record the official MCP and SQLite interrupt smoke commands during regression verification. |
| `artifacts/week08/regressions/skeleton.txt` | Records the untouched application skeleton’s own tests in isolation. |
| `artifacts/week08/regressions/app_mcp_logging.txt`<br>`artifacts/week08/regressions/app_stage_tests.txt` | Verify that the MCP logs exclude the synthetic credentials and retain the assembled-stage regression result. |
| `artifacts/week08/file-inventory.md` | Lists the changed and new files retained for manual review. |
| `artifacts/week08/final_verification.txt` | Preserves the command record, final application status, verifier output and checks performed for handover. |
