# Week 10 verification

| Exercise | Evidence |
| --- | --- |
| Read project and course traces separately | `starter/loader.py` validates the shared contract. The report and pytest output identify the actual stream. |
| Measure outcome reliability | `artifacts/week10_free.json` includes the numerator, denominator and unit for each dimension and cohort. Empty denominators produce null. |
| Evaluate the gold set | The report tallies matched unattended cases, route selection and availability, ticket fields, retrieved sections, cited document IDs, tool calls, refusal outcomes and invoice fields/disposition. |
| Reproduce an application comparison | Run `python labs/week10/starter/01_free.py --batch-report artifacts/week10/app_batch_final.json` from the repository root. Each saved batch lists the exact trace IDs for the same 63 inputs in two passes. [Comparison and limitations](../../DECISIONS.md#application-validation-after-integration) |
| Calibrate the local judge | `artifacts/week10/live_judgments.json` contains the live scores, reasons, observed request counts, model digest and generated evaluation steps. |
| Sweep the threshold | `artifacts/week10_judge.json` records the live sweep. `artifacts/week10_judge_replay.json` reports the course recording separately. |
| Exercise the gates | Use `--judge-panel=live` for current evidence. At threshold 0.15 the course recording fails both agreement and false-pass gates. The decision log describes the remaining deliberate failures. |
| Run deterministic CI | `.github/workflows/week10.yml` runs the maintained free tests after verifying the project trace stream exists. |
| Keep the golden cases current | The gold set includes five invoice images, each with a grading sentence, six expected fields and an unattended disposition. |

The supplied human labels predate both the reference and local runs. The project rubric records a concern about case L-09. This completes the brief’s hand-label comparison and written disagreement. An additional independently labelled panel would be a separate validation exercise.
