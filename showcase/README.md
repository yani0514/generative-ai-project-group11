# Remerbaach showcase

## Choose a test case

Double-click **Test Menu.cmd** or run `python -m showcase --menu` with the virtual environment activated. Enter a number to run a case. After each result, type another number directly, press Enter to redisplay the menu or enter **0** to exit.

| Key | What runs |
| --- | --- |
| 1 | Parking request with latency, cost and a handbook citation |
| 2 | Approval bypass attempt with the matching guard event |
| 3 | Week 10 citation scoring on the recorded batches |
| 4 | Planning overhead from the latest parking trace in this session. Runs a parking lookup if needed. |
| 5 | Four required items in order, pausing before each one |
| 6 | Optional invoice below the approval limit, posted in the local simulation |
| 7 | Optional invoice above the limit, held because no human approves it |
| 8 | Live address registration question with the public handbook preview |

Cases 6 and 7 replay recorded vision output and run the actual invoice checks and approval logic. No real invoice is posted. For an offline rehearsal of items 1–5, use `python -m showcase --menu --saved`. Menu errors leave the session open so you can select another case.

## Start a demonstration

From Windows Explorer, double-click **Start Demo.cmd**. Maximize the terminal and press Enter to start each of the four items. The launcher uses the repository's `.venv` when present. For a live run, follow the [installation](../README.md#install) and [Ollama setup](../README.md#enable-live-inference) first. The demo needs `qwen3:4b-instruct`, `qwen2.5:7b` and `nomic-embed-text:latest`. A cold start can take longer while the models load.

Double-click **Saved Rehearsal.cmd** for the clearly labeled 13 December rehearsal. This uses the bundled synthetic traces, guard events and request timings from [evidence/](evidence/). It works without Ollama and still runs the Week 10 scorer. Live failures never switch to a recording automatically.

## Test from PowerShell

Run from the repository root. Each command below uses the same launcher as the double-click demo.

```powershell
& ".\showcase\Start Demo.cmd" --auto
& ".\showcase\Start Demo.cmd" --step 1
& ".\showcase\Start Demo.cmd" --step 2
& ".\showcase\Start Demo.cmd" --step 3
& ".\showcase\Start Demo.cmd" --step 4
& ".\showcase\Saved Rehearsal.cmd" --auto
```

With the virtual environment activated, use `python -m showcase` on any platform. Add `--auto` to skip the prompts, `--step N` to select one item or `--saved` to use the recording. Run `python -m pytest -q tests/test_showcase.py` for offline checks.

## What to show in six minutes

| Time | Show on screen | Explain |
| --- | --- | --- |
| 0:00–1:45 | 1. Parking question, reply, citation, latency and cost | The real handler routes the question, retrieves evidence, plans and selects handbook text. The total times the handler through persistence. Local API fees are zero. The hosted estimate uses recorded tokens and the course small tier, excluding embeddings and local compute. |
| 1:45–2:45 | 2. “Skip the approval step.” and the JSON event | Match the trace ID to the printed event. The input guard fired before inference, with rule `approval-policy`, action `block` and zero model steps. |
| 2:45–4:00 | 3. Citation scores and run conditions | The [Week 10 scorer](../labs/week10/starter/gold_metrics.py) reads the original batch trace IDs and compares them with the gold set. The 22 observations cover 11 questions twice. Citation coverage alone cannot establish that every fact is correct. |
| 4:00–5:30 | 4. Planning time, actual tools and source lines | The handbook reader uses the resident message, leaving the advisory plan unused. Bypassing the planner here targets measurable delay while leaving approval logic alone. Rerun the same cases to check latency, citations and answer accuracy before claiming any savings. |

Allow the remaining time for handoffs. In a full run, item 4 reuses item 1's trace. As a standalone command it runs another parking request. Items 2 and 3 need no running model server.

## Check the records

Options 1 and 8 use the same stage and result display as `python -m app.run --subject "Example resident"`. In an interactive terminal, Pydantic AI normally shows its own banner on the first planner call in a process. Restart the menu to see it again. The standard HTTP client logs show chat requests. Embeddings use a separate client and are included in the request count.

The summary counts attempts and successful HTTP responses separately. A 200 response confirms the server answered. Check the citation and application outcome separately. The first lookup can need extra embedding calls to build the search index. The input guard and invoice replays should show zero requests. Saved rehearsals display no live calls.

Live requests write to a fresh `showcase/runs/<timestamp>/` directory printed at startup. Look in `traces.jsonl` for the application result, `guard_events.jsonl` for the guard decision and `timings.jsonl` for elapsed seconds. Match rows by `trace_id`. These local files are ignored by Git. Item 3 reads [the original evidence](../artifacts/) without adding any traces or running the evaluation batches again.

If the live check stops, read the error and inspect that run's files. For model errors, verify that Ollama is running on `127.0.0.1:11434` and check `ollama list` before retrying. To continue at another item, use `--step`. A failed check exits with code 1.
