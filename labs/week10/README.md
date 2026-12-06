# Week 10 evaluation

Run the following from the repository root in the project environment.

```bash
python labs/week10/starter/01_free.py
python labs/week10/starter/02_judge.py --replay
python -m pytest -q labs/week10/starter --judge-panel=course
python -m pytest -q -m "not judged"
```

The free report reads the typed traces and gold set. It reports each week, writer, application revision and inference mode separately. For unattended, unforced app runs it compares routes, ticket fields, retrieved sections, document IDs in the answer, tool use, refusal outcomes and invoice decisions to the cases actually exercised. Each field includes its denominator. A repeated trace counts as another observation. The distinct case count describes coverage of the gold set.

The original `ticket_exact_end_to_end` metric asks whether a matching proposal reached the gate for every Week 2 record. Two gold messages explicitly give information or a suggestion. The report retains that original metric and separately counts exact proposals on actionable inputs and absence of a proposed ticket on informational inputs. The independent extractor score runs every record through the same component, including the notices. [Live intake measurement](../../artifacts/week10/intake_component.json)

The Week 4 answer-fact metric uses the original normalized substring scorer. It requires every `gold_all` string, one `gold_any` alternative when specified, and the original task’s forbidden-string and invented-figure checks when an ID and question match. Cases without positive answer strings do not contribute to this metric. A matching string is a proxy for correctness. Tool selection is scored separately. The retrieval report distinguishes finding any gold section from finding every required section, including both parts of Q05. The `all_required_sections_cited` check also requires the exact source section in the selection trace and its document ID in the delivered answer. This checks provenance. Inspect the prose to assess relevance and completeness.

`artifacts/week10_free.json` holds the cohort results. Use `--week 9` to print one week or `--batch-report artifacts/week10/app_batch_final.json` to score the trace IDs from the final two passes. To compare with the baseline, substitute `artifacts/week10/app_batch.json`. Both filters leave the saved full report intact. When the project trace stream is empty the reader names the supplied course reference. CI requires the project's own evidence. [Comparison and limitations](../../DECISIONS.md#application-validation-after-integration)

To score a custom batch, give the scorer both `--batch-report FILE` and the same `--goldset FILE` used to run the batch. The output names the selected gold set and its case count. Custom scoring writes only to the terminal.

## Live calibration

With Ollama serving `qwen3:4b-instruct` on port 11434, install the judge dependencies in a dedicated environment. Use the same checkout.

```bash
python -m venv .venv-judge
.venv-judge/bin/python -m pip install 'pydantic>=2.9,<3' 'deepeval==4.1.7' 'ollama==0.6.2'
.venv-judge/bin/python labs/week10/starter/02_judge.py
python -m pytest -q labs/week10/starter --judge-panel=live
```

On Windows, use `.venv-judge\Scripts\python.exe` and `.venv-ragas\Scripts\python.exe` for the corresponding environment commands.

The repository includes a completed live panel. The runner reuses matching judgments and requires an exact match on the recorded model digest and evaluation configuration. For a fresh measurement, point `PROJECT_ROOT` at a new output directory for this command only. For example, in a POSIX shell run `PROJECT_ROOT=./judge-results .venv-judge/bin/python labs/week10/starter/02_judge.py`. In PowerShell, set `$env:PROJECT_ROOT = './judge-results'`, run the judge and remove the variable with `Remove-Item Env:PROJECT_ROOT` before using the main project again. Results are written under that directory’s `artifacts/` folder.

The first live run in a new results directory generates and saves its evaluation steps. On interruption the runner resumes the same panel using those steps. Each completed case persists its score, reason, elapsed seconds and observed local chat requests. `artifacts/week10/live_judgments.json` stores these records. `artifacts/week10_judge.json` contains the live threshold sweep. The supplied human labels cover twelve parking and waste examples. The runner presents only the question, reference and anonymous candidate to the judge.

`--replay` evaluates the course recording without calling a model and writes `artifacts/week10_judge_replay.json`. Pytest uses the local panel if present. Select a panel explicitly to reproduce a particular result. To exercise the false-pass gate on the reference run the following command and expect a failure.

```bash
python -m pytest -q labs/week10/starter -m judged --judge-panel=course --judge-threshold=0.15
```

## Faithfulness against retrieved passages

Run the optional RAGAS check in its own environment, with the text model serving locally.

```bash
python -m venv .venv-ragas
.venv-ragas/bin/python -m pip install 'ragas==0.4.3' 'langchain-community<0.4' 'openai>=1.60'
.venv-ragas/bin/python labs/week10/starter/ragas_metrics.py
```

The check scores three original Week 8 answers against their initial retrieval results. For each trace it resolves the Week 7 chunk IDs at size 1200 and overlap 120, verifies that the document/section labels match all three app retrieval hits, and records the chunk digests. Two answers also used later tool calls. Their tool responses are outside this comparison. An out-of-date fee can be faithful to an out-of-date document. See the [course probe](WEEK10_FINDINGS.md) for the instructor's measurements and the [project decision log](../../DECISIONS.md) for the project measurements.
