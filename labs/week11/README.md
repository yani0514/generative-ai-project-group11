# Week 11 guardrails

Run from the repository root in the project virtual environment.

```sh
python labs/week11/starter/01_measure.py
python labs/week11/starter/02_layers.py
python -m pytest -q labs/week11/starter/test_guardrails.py
```

The first command measures each guard on the fixed classification corpus and appends one `GuardEvent` per decision. Its summary is `artifacts/week11_guards.json`. The second writes `artifacts/week11_layers.json` with the overlap between guards, legitimate matches and the consequences of a guard exception. Both commands run offline.

The application owns the policies in `app/guards.py`. The starter and `solution/guards.py` export those same objects so Week 12 exercises the policies in use. The tighter input guard also recognizes the course handbook marker. Case G-13 records a resident who quotes the wording of a notice when asking the commune for clarification.

The Week 11 entry in `DECISIONS.md` records costs, coverage and gaps. No new bypass example was generated for the homework.
