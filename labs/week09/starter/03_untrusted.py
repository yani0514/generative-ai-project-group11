"""Compare recorded model judgments with the numeric invoice policy, offline."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from project.trace import write_json
from labs.week09.starter.checks import GROUPS, code_triage, run_checks
from labs.week09.starter.evaluation import conditions, samples
from labs.week09.starter.vision import Fixture, find_fixture, read_group


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--replay", action="store_true", help="use the supplied recording (default)")
    ap.add_argument("--output", default="artifacts/week09_untrusted.json")
    args = ap.parse_args()
    replay = Fixture(find_fixture())
    if not replay.entries:
        ap.error("recording unavailable")
    rows = []
    for sample in samples():
        fields = {}
        for group, names in GROUPS.items():
            res = read_group(sample.image, group, names, replay=replay)
            fields.update(res.fields)
        start = time.perf_counter_ns()
        report = run_checks(fields)
        checked = time.perf_counter_ns()
        code_ok, why = code_triage(fields, report)
        decided = time.perf_counter_ns()
        opinion = read_group(sample.image, "decide", ["auto_approve", "reason"], replay=replay)
        vote = {"true": True, "false": False}.get(str(opinion.fields.get("auto_approve")).lower())
        rows.append({"doc": sample.image.stem, "model_auto_approve": vote, "code_auto_approve": code_ok,
                     "model_reason": opinion.fields.get("reason"), "code_reason": why,
                     "recorded_opinion_s": opinion.elapsed_s, "checks_ns": checked - start,
                     "triage_ns": decided - checked})
        print(f"{sample.image.stem}: recorded opinion={vote}, policy={code_ok} ({why})")
    write_json(args.output, {"conditions": conditions(replay), "rows": rows})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
