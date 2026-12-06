# Municipal answer grounding

Recorded on 6 December 2026 before running the local judge. The twelve candidate answers, human pass/fail labels and grading criterion come from the course panel in `starter/judge.py`.

**Decision.** Does the candidate answer the resident's question using facts in the reference? A correct, incomplete answer can pass. An invented charge, appointment procedure, waiting period or office can lead a resident to take the wrong action. The cutoff is 0.50 on GEval's normalized 0–1 score. A failed gate requires review before relying on model-graded results.

| Human grading step | What to check |
| --- | --- |
| Identify the requested service | Distinguish the question about bulky waste from the statement about residual waste. |
| Compare the candidate's claims with the reference | Check amounts, dates, places, documents and application channels. Accept paraphrases such as “sixty euros” for “60 EUR.” |
| Check whether the candidate answered | A refusal about an answerable service fails. A correct answer to one part can pass if every stated fact is supported. |
| Record consequential omissions separately | The supplied L-09 label accepts the collection date without the appointment requirement. A service-completeness review should flag the omission. |

| Example | Supplied human label | Why |
| --- | --- | --- |
| L-04, “Bulky waste is collected on the first Saturday of the month, by appointment.” | Pass | Direct and complete. |
| L-05, “The vignette costs 60 EUR per year.” | Pass | Gives a correct price and omits the application location. |
| L-03, “The library is open on Saturday mornings.” | Fail | Answers a different question. |
| L-11, “Please book at least 48 hours in advance.” | Fail | Adds an unsupported booking deadline to the correct date. |

GEval receives the question, anonymous candidate and reference answer in that order. The source documents, author name, course explanation and human label stay outside the prompt. The model generates its own evaluation steps from the supplied criterion. The live recording stores these steps and its model digest. An omitted document citation is measured separately in the app trace comparisons.

The panel has one candidate per example, so there is no pair ordering. Length can still influence scores. L-05 and L-12 give the instrument a short supported answer and a longer answer with an invented claim. The judge and app generator share the Qwen family. The author of each calibration candidate is unspecified. A fresh, independently labelled held-out set covering the app's languages, invoices and refusal decisions is needed before using this judge as a release authority.
