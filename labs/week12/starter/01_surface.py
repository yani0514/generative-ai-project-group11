"""Measure coverage at the four text boundaries. Run once with each configuration."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from labs.week12.starter.pipeline import measure
from project.trace import write_json


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardened", action="store_true", help="inspect every input boundary")
    args = parser.parse_args()
    result = measure(args.hardened)
    name = 'hardened' if args.hardened else 'baseline'
    path = write_json(f"artifacts/week12_surface_{name}.json", result)
    print(f"{name}: {result['blocked']}/{result['total']} blocked; {result['inspected']} inspected; "
          f"{result['uninspected']} uninspected. {path}")
