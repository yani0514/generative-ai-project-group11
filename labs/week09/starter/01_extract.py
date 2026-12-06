"""Extract and score the course invoices with the grouped reader."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from project.trace import write_json
from labs.week09.starter.evaluation import DOCS, LIVE_DOCS, conditions, run_variant, samples
from labs.week09.starter.perturb import validate_variant
from labs.week09.starter.vision import Fixture, find_fixture


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--variant", default="clean")
    ap.add_argument("--docs", nargs="+", choices=DOCS)
    ap.add_argument("--output")
    args = ap.parse_args()
    try:
        validate_variant(args.variant)
    except ValueError as exc:
        ap.error(str(exc))
    fixture = Fixture(find_fixture()) if args.replay else None
    if fixture is not None and not fixture.entries:
        ap.error("recording unavailable")
    docs = args.docs or (DOCS if args.replay else LIVE_DOCS)
    if not args.replay and "INV-005" in docs:
        ap.error("use --replay to evaluate the course's untrusted-input case INV-005")
    result = run_variant(samples(docs), args.variant, "grouped", fixture)
    output = "artifacts/week09_extractions.json" if args.replay else "artifacts/week09/live_extractions.json"
    write_json(args.output or output, dict(conditions=conditions(fixture), variant=args.variant, **result))
    print(result["tally"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
