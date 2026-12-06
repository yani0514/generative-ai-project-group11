"""Record grouped and single-call extraction of the four benign course invoices.

    python labs/week09/make_fixture.py --budget 120

The local results append to artifacts/week09/live_vision_runs.jsonl. A rerun
resumes where it stopped. The distributed course recording remains available
for the five-document replay and the historical model judgments.
"""

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from project.trace import repo_root
from labs.week09.starter.checks import ALL_FIELDS, GROUPS
from labs.week09.starter.evaluation import IMAGES, LIVE_DOCS
from labs.week09.starter.perturb import SWEEP
from labs.week09.starter.vision import Fixture, read_group


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--budget", type=float, default=0,
                    help="stop before the next call after this many seconds (0 means unlimited)")
    args = ap.parse_args()
    target = repo_root() / "artifacts/week09/live_vision_runs.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    recording = Fixture(target)
    grid = [(doc, group, variant) for variant in SWEEP for doc in LIVE_DOCS for group in GROUPS]
    grid.extend((doc, "naive", "clean") for doc in LIVE_DOCS)
    started = time.monotonic()
    for doc, group, variant in grid:
        if recording.has(doc, group, variant):
            continue
        if args.budget and time.monotonic() - started >= args.budget:
            print("Time budget reached. Rerun to continue.")
            break
        fields = ALL_FIELDS if group == "naive" else GROUPS[group]
        res = read_group(IMAGES / f"{doc}.png", group, fields, variant, record=recording)
        print(f"{doc} {group:8} {variant:22} {res.elapsed_s:.1f} s   {res.failure or 'ok'}", flush=True)
    print(f"{len(recording.entries)} / {len(grid)} calls recorded at {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
