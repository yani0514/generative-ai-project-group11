# Week 8 application integration

The assembled application is in `app/`. Its text workflow uses the earlier
routing, extraction, public retrieval, planning and handbook tools. Week 8
adds retry policies and a SQLite-backed operator approval gate. Week 9 also
uses that gate for invoices requiring review. The original skeleton and file
copying exercise are available in the [course handout](../../CODE%20WEEK1-11/week08/INTEGRATION.md).

## Check the assembled application

Activate the project environment and run these commands from the repository root.
The stage list, regression tests and artifact verifier run without model inference.

```sh
python -m app.run --stages
python -m pytest -q labs/week08/tests
python -m project.verify
```

To exercise the live intake path, start Ollama with the configured models and
submit a synthetic service request. The operator can approve, reject or edit
it. With `--unattended`, a draft that reaches approval times out and records a
blocked outcome. [Setup and operator commands](../../README.md)

```sh
python -m app.run --route request "The badge reader at the main entrance is broken. Please repair it."
```

The implementation and the Week 8 record show the retry budgets, evidence
included in approval proposals, and behavior after a timeout.
[Application pipeline](../../app/pipeline.py) · [Approval graph](../../app/graph.py) · [Week 8 decisions](../../DECISIONS.md#week-8)
