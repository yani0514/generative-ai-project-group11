# Remerbaach municipal help desk

This command-line application answers questions about **Remerbaach**, a fictional commune, drafts service tickets, and checks invoice images. It runs models locally through Ollama. Ticket submission and invoice posting are simulations. The handbook, residents and invoices are course data.

## Install

From the repository root, create a Python environment. Python 3.13 is the version used for the maintained test suite. On systems with multiple Python installations, use the Python 3.13 interpreter for the first command.

```sh
python -m venv .venv
```

Activate it with `. .venv/bin/activate` in a POSIX shell or `.\.venv\Scripts\Activate.ps1` in PowerShell. Then install the application and test runner.

```sh
python -m pip install -e . "pytest>=8,<10"
python -m app.run --stages
```

### Try an invoice without Ollama

```sh
python -m app.run --vision-replay --unattended --image labs/week09/images/INV-002.png "Check this invoice."
```

The expected outcome is `ok` and the simulated posting is EUR 851.00. The purchase order is absent, which this supplier permits. Change the filename to `INV-001.png` to see a clean invoice held for approval because its total exceeds EUR 1,000. With `--unattended`, the hold ends in `blocked`. The command prints a trace ID for either outcome.

### Run the verifier or recording with Docker

With Docker Compose available, the included service can verify the repository and run the same recorded invoice. Run these commands from the project root.

```sh
docker compose build course
docker compose run --rm course
docker compose run --rm course python -m app.run --vision-replay --unattended --image labs/week09/images/INV-002.png "Check this invoice."
```

Compose mounts the repository at `/app`, so generated traces appear in the project's `artifacts/` directory. For live requests, use the Python setup below with Ollama listening on the application's loopback endpoint. The supplied Compose file defines just the course container.

### Enable live inference

Install Ollama and configure its server with `OLLAMA_CONTEXT_LENGTH=8192`, as specified in the course brief. In a POSIX shell, start it with `OLLAMA_CONTEXT_LENGTH=8192 ollama serve`. In PowerShell, set `$env:OLLAMA_CONTEXT_LENGTH = '8192'` and then run `ollama serve`. If the Ollama desktop service already occupies the port, configure and restart that service. The app expects the server on `127.0.0.1:11434`.

In another terminal, pull the models used by the workflows you want to run. The complete set is approximately 11 GB.

| Model | Command | Used for |
| --- | --- | --- |
| Qwen 3 4B Instruct | `ollama pull qwen3:4b-instruct` | Routing, intake and specialist replies |
| Nomic Embed Text | `ollama pull nomic-embed-text` | Semantic retrieval |
| Qwen 2.5 7B | `ollama pull qwen2.5:7b` | Planning and tool-assisted answers |
| Qwen 3 VL 4B | `ollama pull qwen3-vl:4b` | Reading invoice images |

Use `ollama list` to check availability. Run the following in the activated Python environment.

```sh
python -m app.run "When is the recycling centre open?"
python -m app.run "The badge reader at the main entrance is broken. Please repair it."
python -m app.run --unattended --image labs/week09/images/INV-002.png "Check this invoice."
```

## Run the four showcase items

For a numbered menu, run `python -m showcase --menu` or double-click [Test Menu.cmd](showcase/Test%20Menu.cmd). Choose **5** for the guided run or select any individual case.

On Windows, double-click [Start Demo.cmd](showcase/Start%20Demo.cmd) and press Enter before each item. It uses the repository's `.venv` if available. With the environment activated, the equivalent command is `python -m showcase`. See the [showcase guide](showcase/README.md) for individual steps, saved rehearsal and evidence locations.

## What the app does

**Handbook questions.** The app retrieves public passages, plans an answer, and can call its handbook search and calculator. Public corpus documents have an ID, version, status and named sections. Only current corpus material is eligible for resident answers. The answer path selects supporting passages and prints their document IDs in brackets. For a question spanning a move and a vehicle, it can search each service separately. The trace records the exact section labels in `agent.run_task` under `consulted_sources` and `cited_sources`. Read the corresponding document in `corpus/` to check the claim. The supplementary service handbook contains forms, office procedures and fee schedules. [Public corpus](corpus) · [Service handbook](app/handbook.py)

**Service tickets.** The intake record contains a category, urgency, optional due date, and a quote from the message. The app validates the proposal and asks an operator to approve it. Enter `approve`, `reject`, or a JSON edit such as `{"verdict":"edit","arguments":{"urgency":"urgent"}}`. The gate validates the final arguments. An unanswered or rejected proposal produces no submission. An informational notice can be acknowledged without opening a ticket. Status enquiries and complaints follow separate routes. The CLI has no connection to a municipal case-status system. [Intake schema](app/extractor.py) · [Approval logic](app/graph.py)

**Invoices.** Two vision calls extract six nullable fields. The first reads invoice number, purchase order and currency. The second reads net, VAT and total. Code checks the supplier's identifier formats, EUR currency, amount bounds, cent arithmetic and 17% VAT rate. Only a complete, clean read within the EUR 1,000 automatic approval limit can post directly. A partial read or a failed check goes to a person when at least one group could be read. An unreadable page is refused. Reviewers can correct a draft, and the gate checks it again. Internally consistent wrong amounts can still pass. [Checks and limits](labs/week09/starter/checks.py) · [Measured failure modes](labs/week09/README.md)

**Resident memory.** A CLI `--subject` provides context for the public handbook preview. Private resident facts live behind a separate, authenticated MCP service. Start it with `python -m app.mcp_server`. Its streamable HTTP endpoint defaults to `http://127.0.0.1:8000/mcp`. Requests carry a bearer token. The server matches its SHA-256 digest against the `WEEK06_PRINCIPALS` JSON mapping of synthetic subject names to digests. It exposes `remember`, `recall`, `forget`, `open_case` and `case_subject`. Facts and case handles remain scoped to the authorized subject. [MCP implementation](app/mcp_server.py) · [Authorization tests](tests/test_application_stages.py)

To exercise the authenticated service from a fresh checkout, run the integration test below. It provisions temporary tokens and a store, starts two service instances, and checks that only the owner can recall and delete a fact. For a manual client run, the Week 6 reproduction also shows how to set the server’s digest mapping and the client’s `WEEK06_TOKEN`. [Manual two-server setup](DECISIONS.md#reproduce-the-two-server-memory-demo)

```sh
python -m pytest -q -s tests/test_application_stages.py::test_application_mcp_catalog_and_authorization_across_servers
```

## CLI reference

Run `python -m app.run --help` for the installed command's option list. Quote a multiword request as one positional argument.

| Option | Effect |
| --- | --- |
| `--stages` | Show the assembled stages and whether any is a stub. The planner is advisory and the optional model reviewer is disabled. |
| `--route request\|info\|status\|complaint\|other` | Force one route for a text request. Useful for testing a single branch. Evaluation identifies forced runs separately. |
| `--subject NAME` | Include the public handbook preview on a text request. |
| `--case-id ID`, `--week N` | Set a trace's case ID or reporting week. Ordinary requests receive a stable generated ID and use the latest built week. |
| `--image PATH` | Send a page to the invoice workflow. A positional request is still required. |
| `--variant SPEC` | Apply an image transformation such as `scale=0.4+jpeg=20`. The default is `clean`. |
| `--vision-replay` | Use recorded vision results for matching original course images and variants. Text requests in a batch still use live inference. |
| `--unattended` | Immediately time out any approval that requires a person. Batch mode enables this automatically. |
| `--batch`, `--goldset FILE`, `--repeat N` | Run the project gold set or an explicitly selected gold set through the app for N passes. |
| `--recorded-invoice CASE-ID` | In a batch, replay a selected course invoice and keep other invoices live. Repeat this option for additional IDs. |
| `--batch-report FILE` | Save the trace IDs for this batch and outcome counts for each pass. Supply a new filename in an existing directory. |

Single requests print the steps, elapsed times, guard interventions, answer, outcome and trace ID. `ok` means the workflow completed. `refused` means it declined the request. `blocked` includes policy holds and unanswered approvals. `degraded` signals a partial result or an unavailable dependency. `error` signals an application failure. The CLI also checks that the trace reached disk. Exit code 0 includes intentional holds and refusals, so inspect the outcome when using the CLI from a script.

## Where state and results go

| Location | Contents |
| --- | --- |
| `artifacts/traces.jsonl` | One typed trace per request, including settings, step outcomes, inference mode, tools, timings and final disposition. Batch records can be joined to the original gold input. |
| `artifacts/guard_events.jsonl` | Input, retrieved passage, tool result, image text, tool argument and output inspections, linked by trace ID. Events store rule IDs and actions. |
| `artifacts/week08_app_approval.sqlite` | Simulation checkpoints, including the operator-facing proposal and decision. `WEEK08_APPROVAL_DB` overrides the path. `WEEK08_APPROVAL_TIMEOUT` sets an interactive deadline in seconds, up to 300 and defaulting to 120. |
| `artifacts/memory_store.json` | The MCP fact and case store. `WEEK06_STORE` overrides the path. `PORT` overrides the service port. |
| `artifacts/goldset.json` | Cases and expected behavior used for evaluation. |
| `artifacts/week09/photo_sweep.json` | Six image variants of the photographed invoice, checked against the printed amounts. [Results](artifacts/week09/photo_sweep.json) · [Photo traces](artifacts/week09/photo_traces.jsonl) |
| `artifacts/week10_free.json` | Offline reliability and gold comparisons by week, writer, revision and inference mode. |
| `artifacts/findings.json` | Tracked findings, their scope and the regression tests for each closure. |

By default the app finds the project root and uses its `artifacts/` directory. Set `PROJECT_ROOT` to a separate directory for an isolated run. For a batch using an isolated directory, pass `--goldset` with the path to the cases you want to run and ensure their image paths resolve.

The public app is intended for synthetic data. The general trace and the approval record have different purposes and retention implications. New app traces mask supported ticket references. Operator checkpoints retain the original evidence for review. Historical records and free-form text can still contain identifying details. [Data handling assessment](labs/week12/red_team_report.md)

## Use the application from Python

`app.pipeline.handle` is the same entry point as the single-request CLI. It returns a typed `Trace`. Its `output` is the resident-facing answer, `outcome` is the workflow disposition, and `steps` contains structured evidence. A caller should check `outcome` before using the result.

```python
from app.pipeline import handle

trace = handle("What are the recycling centre hours?", unattended=True)
print(trace.output)
print(trace.outcome, trace.trace_id)
```

By default, the app appends the minimized trace to the project evidence stream. Pass `path=` to choose another trace file, or `persist=False` for an in-memory trace. Approval checkpoints have their own storage setting. A persisted trace can therefore differ from the resident-facing return value in how it represents identifiers.

To inspect an existing run, load the typed records and look up its trace ID.

```python
from project.trace import read_traces

traces = {record.trace_id: record for record in read_traces()}
# Replace the placeholder with the ID printed by app.run.
record = traces["<trace-id>"]
for step in record.steps:
    print(step.name, step.ok, step.detail)
```

## Test and evaluate

```sh
python -m pytest -q -m "not judged"
python -m pytest -q labs/week10/starter --judge-panel=live
python -m project.verify
python labs/week10/starter/01_free.py
```

The first command runs the application and maintained weekly tests, including local MCP integration tests. The second evaluates the saved live judge panel. The verifier checks the artifact contracts. The free report reads traces and computes metrics without calling models. To rerun the model judge or the separate RAGAS experiment, follow the [Week 10 guide](labs/week10/README.md).

The extractor can also be measured on the ten labelled Week 2 messages in isolation, including the two informational messages. Run `python -m labs.week10.starter.measure_intake` for the live component score. The full batch below measures whether a real resident message actually reached a gate and produced the expected ticket fields. [Component results](artifacts/week10/intake_component.json)

With all four models available, collect two new unattended passes and score exactly those traces. Use a fresh report filename on each run.

```sh
python -m app.run --batch --repeat 2 --recorded-invoice INV-005 --batch-report artifacts/week10/new_batch.json
python labs/week10/starter/01_free.py --batch-report artifacts/week10/new_batch.json
```

This evaluation covers 63 cases. Each pass uses live inference for the ordinary text and invoice paths. The selected invoice uses its original recording. Some inputs are deliberately held before inference. The filtered scoring command prints the selected batch to the terminal. Run `python labs/week10/starter/01_free.py` without options to update the saved report for all runs. Read the factual, citation, routing and approval metrics alongside the outcome counts. A completed workflow can still give an incorrect answer.

For a custom batch, pass the same `--goldset FILE` to both `app.run` and `01_free.py`. The scorer prints the file and case count it used. A custom score leaves the project-wide report intact.

## Validation results

The final evaluation ran 63 cases twice. Across those passes, 22/22 answerable handbook replies cited all required sections, 16/16 actionable ticket proposals matched the expected fields, and 10/10 invoice reads matched all six fields. Two invoice observations used the course recording. Approval holds and refusals are expected outcomes for some cases. Older fee labels, synthetic invoices and the small judge panel limit what the scores establish. [Before-and-after comparison](DECISIONS.md#application-validation-after-integration) · [Final batch](artifacts/week10/app_batch_final.json)

## How the weeks fit together

| Week | Contribution to the project |
| --- | --- |
| 1 | Model configuration and typed, append-only execution traces. |
| 2 | Evidence-backed extraction into the service-ticket schema. |
| 3 | Five-way routing and checks on routing evidence. |
| 4 | Bounded handbook search and calculator tool loop. |
| 5 | Advisory plan validation. The separate lab compares alternative agents on a toy repository. |
| 6 | Resident-scoped memory and a stateless authenticated MCP interface. |
| 7 | Indexed handbook retrieval, section identities and source eligibility. |
| 8 | Bounded retries, fallbacks and an operator approval gate backed by SQLite. |
| 9 | Structured invoice reads, deterministic checks and image degradation experiments. |
| 10 | Gold comparisons, reliability metrics, local judge calibration and CI gates. |
| 11 | Measured input, output and pre-action guard policies. |
| 12 | Coverage across four incoming channels, documented findings and regression evidence. |

The application lives in `app/`, shared contracts in `project/`, and weekly experiments in `labs/`. The decision log records the measurements behind each design choice. The separate course pack includes the Week 12 handout. The BPINFOR-132 course brief calls for a Week 13 governance assessment, a project report, an individual contribution statement from each member and a Week 14 showcase. [Decision log](DECISIONS.md)

## Changing the app

- **Handbook updates.** The app reads Markdown in `corpus/`. Each document has a stable `doc_id`, a title, a version, a status and named sections. Preserve those IDs when correcting wording. Mark retired guidance as superseded and start a fresh process to rebuild the cached public index. The Week 7 integration test verifies that the application uses the same published corpus as the lab. If you introduce a new edition, update the corresponding dataset and its labelled sections together. [Corpus loader](app/corpus_loader.py) · [Integration test](labs/week07/tests/test_memory_integration.py)
- **New evaluation cases.** Add a unique case ID, week, resident question, expected behavior and task-specific labels to `artifacts/goldset.json`. Invoice cases also require a repository-relative image path. Keep expected answers outside the inference path. A change to a published tariff can make an older label obsolete. Preserve the dated baseline, record which source applies, and score the new edition separately. [Gold case contract](project/contracts.py)
- **Regression checks.** Exercise the normal CLI as well as the affected component. An extractor can correctly read a request that the router sends to the wrong service. Compare the trace, final response and any simulated action, then run the test suite and verifier. Record the decision, trade-off and evidence in the decision log. [Decision log](DECISIONS.md)

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `python` cannot import an app dependency | Activate the project environment and run `python -m pip install -e .` from the directory containing `pyproject.toml`. |
| Live requests time out or degrade | Run `ollama list`, check the required model names and the server context setting, and inspect failed steps in the trace. The first query can include model loading and index construction. |
| A replayed custom photo is refused | Use live inference for a new photo. Replays identify the original course images by content hash as well as filename. |
| A valid invoice was held | Inspect its total, failed checks and the gate verdict. Clean high-value invoices still require approval. |
| A metric shows `n/a` | Check its denominator and run conditions. Consistency requires repetitions under matching conditions. |

The Week 9 camera exercise compares six variants of a photograph of the printed sample invoice against the amounts on the page. [Printable PDF](labs/week09/sample-invoice.pdf) · [Photograph](labs/week09/images/INV-009-photo.webp) · [Reproduction command](labs/week09/README.md#run-the-camera-sweep) · [Photo comparison](DECISIONS.md#photographed-invoice)
