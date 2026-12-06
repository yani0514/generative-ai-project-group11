"""Score archived and new contract traces. No model calls."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from dimensions import report
from loader import forced_route, load_goldset, load_traces, repo_root, source_of, traces_path
from gold_metrics import score_gold
from project.contracts import GOLDSET_PATH
from project.trace import utc_now, write_json


def cohort(trace: dict) -> str:
    settings = trace["conditions"]["settings"]
    source = source_of(trace)
    mode = settings.get("inference") or ("replay" if settings.get("replay") else
                                        "live" if "replay" in settings else "archived")
    parts = [f"week{trace['week']:02}", source, mode]
    if source == "app":
        if settings.get("skeleton"):
            parts.append(settings["skeleton"])
        parts += ["unattended" if trace["notes"].get("unattended") else "operator"]
        if forced_route(trace):
            parts.append("forced-route")
    return "/".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--week", type=int, help="print a single week's cohorts")
    parser.add_argument("--batch-report", type=Path, help="score only the trace IDs saved by app.run")
    parser.add_argument("--goldset", type=Path, help="print scores using this gold set instead of the project set")
    args = parser.parse_args()
    traces = load_traces(week=args.week)
    path, reference = traces_path()
    if args.batch_report:
        ids = json.loads(args.batch_report.read_bytes())["trace_ids"]
        wanted = set(ids)
        traces = [t for t in traces if t["trace_id"] in wanted]
        if not ids or len(wanted) != len(ids) or {t["trace_id"] for t in traces} != wanted:
            parser.error("batch report is empty, repeats IDs, or refers to traces missing from this selection")
    print(f"Trace source: {'course reference' if reference else 'project'} ({path})")
    gold_path = args.goldset if args.goldset is not None else repo_root() / GOLDSET_PATH
    try:
        gold = load_goldset(gold_path)
    except (OSError, ValueError) as exc:
        parser.error(f"Cannot load gold set {gold_path}: {exc}")
    print(f"Gold set: {gold_path.resolve()} ({len(gold)} {'case' if len(gold) == 1 else 'cases'})")
    groups = defaultdict(list)
    for trace in traces:
        groups[cohort(trace)].append(trace)
    rows = {}
    for group, records in sorted(groups.items()):
        dims = report(records)
        dates = [t["conditions"]["run_date"] for t in records]
        row = {"runs": len(records), "first_run": min(dates), "last_run": max(dates),
               "models": sorted({t["conditions"]["model"] for t in records}),
               "dimensions": {d.name: {**asdict(d), "value": d.value} for d in dims}}
        if not reference and group.endswith("/unattended"):
            row["gold"] = score_gold(records, gold)
        rows[group] = row
        print(f"\n{group} ({len(records)} runs)")
        for d in dims:
            print("  " + d.line())
        if "gold" in row:
            for name, result in row["gold"]["metrics"].items():
                print(f"  {name:<32} {result['passed']}/{result['total']}")
    if args.week is None and args.batch_report is None and args.goldset is None:
        source_path = str(path.relative_to(repo_root())) if path.is_relative_to(repo_root()) else str(path)
        write_json("artifacts/week10_free.json", {
            "evaluated_at": utc_now(), "trace_source": "course reference" if reference else "project",
            "path": source_path, "runs": len(traces), "model_calls": 0, "cohorts": rows})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
