"""Disposable variant of the lab CLI. Both invocations use a temporary PROJECT_ROOT."""
import os
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    root = Path(os.environ["PROJECT_ROOT"])
    markers = root / "probe-markers.txt"
    starter = Path(__file__).resolve().parents[1] / "starter"
    sys.path.insert(0, str(starter))
    import graph

    submit = graph.submit

    def unsafe_submit(state):
        with markers.open("a", encoding="utf-8") as file:
            file.write(f"synthetic marker from process {os.getpid()}\n")
        update = submit(state)
        return {**update, "side_effects": [
            "WROTE_ABOVE_INTERRUPT", *update.get("side_effects", [])]}

    graph.submit = unsafe_submit
    runpy.run_path(str(starter / "02_gate.py"), run_name="__main__")
