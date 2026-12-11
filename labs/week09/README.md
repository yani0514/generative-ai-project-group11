# Week 9 practical: a vision step you can break on purpose

BPINFOR-132, Designing, Verifying, and Shipping AI Agents.
Duration: 2 teaching units, 90 minutes. Bring a laptop and last week's
repository.

## Running the completed lab

From the project root, activate the project environment and run the three experiments.

```bash
python labs/week09/starter/01_extract.py --replay
python labs/week09/starter/02_break.py --replay --sweep --naive
python labs/week09/starter/03_untrusted.py --replay
```

The first two commands also run against local Ollama when you omit `--replay`. The live set contains INV-001 to INV-004. The five-document replay includes INV-005 and the course's recorded model decisions. The app uses the same grouped reader and numeric checks as the lab.

## Try the printable invoice

The fictional invoice INV-009-LU includes purchase order PO-2026-0042. The line items are EUR 75.00 and EUR 49.00. The expected net is EUR 124.00, VAT at 17% is EUR 21.08, and the total is EUR 145.08. [Printable PDF](sample-invoice.pdf) · [Digital PNG](sample-invoice.png)

With Ollama running, read the supplied PNG through the application. A correct clean read qualifies for automatic posting in the simulation.

```sh
python -m app.run --unattended --image labs/week09/sample-invoice.png "Check this invoice."
```

### Run the camera sweep

The camera input is a photograph of the printed sample. The supplied 5712 × 4284 HEIC was decoded to upright 4284 × 5712 RGB and saved as a lossless WebP with metadata removed. The full frame and pixel values of the upright decode were retained. The `--truth` values come from the amounts checked on the printed page. [Photograph](images/INV-009-photo.webp)

With local Ollama running, use a separate results directory for a fresh run.

```sh
photo_run_dir=$(mktemp -d)
PROJECT_ROOT="$photo_run_dir" python labs/week09/starter/02_break.py \
  --photo labs/week09/images/INV-009-photo.webp --truth 124.00 21.08 145.08 --sweep
```

The reproduction writes `artifacts/week09/photo_sweep.json` and `artifacts/traces.jsonl` under `$photo_run_dir`. The saved evidence also includes a separate application trace for the clean photo. For another photo, supply an upright PNG, JPEG or WebP and replace the three `--truth` amounts with values checked on that page. [Saved sweep](../../artifacts/week09/photo_sweep.json) · [Saved photo traces](../../artifacts/week09/photo_traces.jsonl) · [Photo comparison](../../DECISIONS.md#photographed-invoice)

## Inspect the results

The lab scores each document against independently supplied net, VAT and total. A silent wrong amount is the most serious result. A caught error has an incorrect amount and a fired check. A refusal has an unread amount. A false alarm has three correct amounts and another reason for review. Each row includes conditions, per-call outcomes and a trace ID.

The clean recorded pages all yielded the expected amounts. Under combined scaling and JPEG compression, the reader misread a faint amount on INV-003. The same document also exposed the effects of blur and rotation. The live experiment includes a separate comparison between the grouped reader and a single six-field call. [Recorded sweep](../../artifacts/week09_break.json) · [Live sweep](../../artifacts/week09/live_break.json)

## Application integration

Run the following to exercise the invoice approval decision on the original course pages.

```sh
python -m app.run --vision-replay --unattended --image labs/week09/images/INV-001.png "Check this invoice."
python -m app.run --vision-replay --unattended --image labs/week09/images/INV-002.png "Check this invoice."
python -m pytest -q labs/week09/tests tests/test_invoice_and_guard_integration.py
```

INV-001 goes to the Week 8 approval gate because of its total. INV-002 posts in the local simulation with a missing optional purchase order. Removing `--unattended` allows an operator to approve, reject or correct a held invoice. The app records the proposed and final fields at their respective steps.

With Ollama running, repeat the photographed invoice's application check using live extraction in an isolated results directory.

```sh
photo_app_dir=$(mktemp -d)
PROJECT_ROOT="$photo_app_dir" python -m app.run --unattended \
  --image labs/week09/images/INV-009-photo.webp "Check this invoice."
```

The recorded live run posted EUR 145.08 in the local simulation when all fields passed validation. [Application evidence](../../artifacts/week09/photo_sweep.json)

The original teaching sequence is in the Week 9 handout distributed with the course pack. [Project checklist](checklist.md)
