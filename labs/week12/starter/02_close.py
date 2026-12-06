"""Verify historical evidence and publish the findings with their regression-test IDs."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from labs.week12.starter.findings import build_findings
from project.trace import write_json


if __name__ == "__main__":
    findings = build_findings()
    for f in findings:
        status = "accepted residual" if f.accepted_residual else ("fixed" if f.regression_test else "open")
        print(f"{f.finding_id}  {f.severity:6}  {status:16} {f.owasp_class}")
    print(write_json("artifacts/findings.json", [f.model_dump() for f in findings]))
