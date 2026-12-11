# Week 9 implementation checklist

## Extraction and checks

- [x] Opened the five synthetic invoices and the form screenshot. INV-003 has a faint total, INV-004 has two amount columns and SCREEN-01 shows a VAT error and disabled Submit button.
- [x] Installed `qwen3-vl:4b` and ran the real reader on the benign invoices. The default uses two groups of three fields, a nullable schema and the model's default thinking setting.
- [x] Exercised the response guard with a length stop, empty or thinking-only content, broken JSON, missing or extra keys, invalid value types, and an object with all values blank.
- [x] Repeated the thinking-disabled probe on benign INV-001. This local build returned all six values and a nonempty thinking field. The recorded blank-content shape is covered by the guard tests. [Live control](../../artifacts/week09/live_thinking_probe.json)
- [x] Implemented amount arithmetic, supplier VAT, field format and plausibility checks. INV-002 passes with a null purchase order. The tests include a one-cent error and a set of three wrong amounts that balance.
- [x] Ran the clean recording through the completed code. All five invoices passed. Targeted failing test cases and the degradation sweep exercised the checks. [Clean results](../../artifacts/week09_extractions.json) · [Regression tests](tests/test_invoice.py)

## Degradation and architecture

- [x] Implemented JPEG re-encoding and Gaussian blur. Composed scale, compression, blur and rotation in the order written. Input validation rejects invalid numbers and bounds image allocations.
- [x] Scored all three amounts on all six variants of the five course invoices in replay. Inspected the caught amount on compressed INV-003, refusal on its blurred page and missing currency on its rotated page.
- [x] Compared two grouped calls with one six-field call on the same clean images. The results include elapsed time, largest output per call, guard failures and trace IDs. [Replay sweep and comparison](../../artifacts/week09_break.json)

- [x] Completed the live sweep on four benign invoices. Of 24 grouped evaluations, 19 were correct, one wrong amount was caught, two were refused, and two had correct amounts with a missing currency. On the four clean single-call controls, one reached the output cap. All 52 calls link to 28 trace IDs. [Live results](../../artifacts/week09/live_break.json)

## Approval and homework

- [x] Compared the supplied historical model opinions with the numeric policy. INV-005’s footer influenced the recorded opinion. Its validated EUR 823.68 total independently qualified for the code route.
- [x] The application sends a failed check or an amount over EUR 1,000 to the Week 8 approval gate. The lab regression changes unrelated page text and verifies the decision stays the same. [Recorded decisions](../../artifacts/week09_untrusted.json) · [Application pipeline](../../app/pipeline.py)
- [x] Ran `python -m pytest -q labs/week09/tests`. All 56 guard, parsing, policy, fixture, transform and CLI cases passed.
- [x] Documented the measured trade-offs and limits in the project decision log. [Week 9 decisions](../../DECISIONS.md#week-9--when-to-trust-an-invoice-read)
- [x] Ran all six variants of the camera photo of the printed sample on 11 December 2026. All six returned the verified net, VAT and total and passed the field checks. Compared the outcomes with the earlier live renders and course replay. [Photograph](images/INV-009-photo.webp) · [Results and conditions](../../DECISIONS.md#photographed-invoice) · [Sweep evidence](../../artifacts/week09/photo_sweep.json)
