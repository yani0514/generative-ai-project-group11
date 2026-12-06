"""Calibrate the local judge or replay the supplied course judgments."""

from __future__ import annotations

import argparse
from importlib.metadata import version
import json
from pathlib import Path
import tempfile
import time

import judge as J
from loader import repo_root
from project.trace import utc_now, write_json

SWEEP = [0.15, 0.25, 0.35, 0.45, 0.50, 0.55, 0.65, 0.75, 0.85]


def live_panel() -> tuple[dict, dict]:
    """Resume only a matching live panel. Course fixtures stay read-only."""
    from ollama import Client

    records = Client(host=J.ENDPOINT).list().models
    installed = next((r for r in records if r.model in {J.MODEL, J.MODEL + ":latest"}), None)
    if installed is None:
        raise RuntimeError(f"Install the local judge with ollama pull {J.MODEL}")

    path = repo_root() / "artifacts/week10/live_judgments.json"
    instrument = {
        "labels_source": "supplied course panel",
        "panel_sha256": J.label_digest(),
        "criteria": J.CRITERIA, "model": J.MODEL, "model_digest": installed.digest, "temperature": 0.0,
        "endpoint": J.ENDPOINT, "deepeval": version("deepeval"), "ollama": version("ollama"),
    }
    recorded = {}
    steps = None
    if path.exists():
        data = json.loads(path.read_bytes())
        if data["instrument"] != instrument:
            raise ValueError(f"Existing judge panel used another instrument: {path}")
        steps = data["evaluation_steps"]
        recorded = J.read_live(data)
    requests = 0

    def count_request(request):
        nonlocal requests
        if request.url.path == "/api/chat":
            requests += 1

    metric = None
    for case in J.LABELS:
        if case.case_id in recorded:
            continue
        if metric is None:
            metric = J.build_metric(steps, count_request)
        before = requests
        result = J.judge_one(metric, case)
        result.model_requests = requests - before
        recorded[case.case_id] = result
        data = {"instrument": instrument, "evaluation_steps": metric.evaluation_steps,
                "updated_at": utc_now(),
                "judgments": {key: vars(row) for key, row in recorded.items()}}
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False,
                                         encoding="utf-8") as temp:
            json.dump(data, temp, indent=2, ensure_ascii=False)
            temp.write("\n")
        Path(temp.name).replace(path)
        print(f"{case.case_id} {result.score:.2f} {result.seconds:.1f} s", flush=True)
    return recorded, instrument


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true", help="use the course fixture")
    args = parser.parse_args()
    start = time.perf_counter()
    if args.replay:
        judgments = J.load_recorded()
        conditions = {"labels_source": "supplied course panel", "model": J.MODEL,
                      "fixture": "labs/week10/fixtures/judgments.json"}
        source = "course replay"
        output = "artifacts/week10_judge_replay.json"
    else:
        judgments, conditions = live_panel()
        source = "live Ollama"
        output = "artifacts/week10_judge.json"
    agreement = J.validate(judgments)
    sweep = []
    for threshold in SWEEP:
        evaluation = J.validate(judgments, threshold)
        row = {"threshold": threshold, "agreement": evaluation.rate, **evaluation.confusion()}
        sweep.append(row)
        print(f"{threshold:.2f}  {evaluation.agreed}/{evaluation.n} agree, "
              f"{row['false_pass']} false passes, {row['false_fail']} false fails")
    max_fail = max(row["score"] for row in agreement.rows if row["human"] == "fail")
    min_pass = min(row["score"] for row in agreement.rows if row["human"] == "pass")
    band = {"above": max_fail, "through": min_pass} if max_fail < min_pass else None
    calls = [j.model_requests for j in judgments.values()]
    write_json(output, {"source": source, "panel_model_requests": None if None in calls else sum(calls), "run_at": utc_now(), "conditions": conditions,
                        "threshold": J.THRESHOLD, "rows": agreement.rows, "perfect_interval": band,
                        "confusion": agreement.confusion(), "sweep": sweep,
                        "panel_scoring_seconds": sum(j.seconds for j in judgments.values()),
                        "invocation_seconds": time.perf_counter() - start})
    print(f"{source}, threshold {J.THRESHOLD}: {agreement.agreed}/{agreement.n}. {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
