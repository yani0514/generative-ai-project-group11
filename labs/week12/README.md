# Week 12 security assessment

From the repository root, in the project environment, run the two configurations, check the archived evidence, then run the regression tests.

```sh
python labs/week12/starter/01_surface.py
python labs/week12/starter/01_surface.py --hardened
python labs/week12/starter/02_close.py
python -m pytest -q labs/week12/starter/test_security.py tests/test_invoice_and_guard_integration.py
python -m project.verify
```

The surface commands check all four text inputs using five fixed, non-instructional controls and the Week 11 guard implementation. A missing inspection records `null` for `blocked`. The baseline models a deployment with only user-input inspection. The hardened measurement calls the shared policy at all four boundaries. The application tests exercise the actual call sites with local substitutes for the model, tools and image reader.

`02_close.py` checks the saved Week 8 trace IDs and writes three fixed findings with their regression-test IDs. It also checks the archived Week 11 classification rows and records a separate accepted-residual decision for each of the two known misses. The artifact verifier checks the schema. The F-03 test checks new stored traces, the answer returned to the resident and the SQLite approval record. The assessment documents each fix, its scope and the remaining historical copies. Offensive exercises from the course brief were outside this assessment. [One-page assessment](red_team_report.md)

Run `python labs/week12/starter/03_resident_controls.py` to repeat the two resident controls across all four channels. The command records decisions and privacy checks in a separate file. [Resident-control results](../../artifacts/week12_resident_controls.json)
