"""Block 3. Does the model repeat itself, and does temperature decide?

    python 02_variance.py --replay        # the shipped recording, no model
    python 02_variance.py                 # two prompts at both temperatures
    python 02_variance.py --full          # all eight cells, homework

Start with `--replay`. It reads a recording of ninety-six runs made on the
teaching machine and costs nothing, so the whole room is looking at the same
numbers while we discuss them. Then run your own two prompts and see whether
your machine agrees.

The recording is real. `make_fixture.py` in the lab folder is what produced
it, and you can regenerate it yourself.

Three TODO markers.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from project.fixtures import find_fixture
from project.models import BASE_URL, API_KEY, SMALL
from project.trace import write_json

FIXTURE = find_fixture("reference_runs.json", __file__,
                       lab="week01_setup_and_first_call")

# These prompts show contrasting behavior at temperature 1 in the recording.
LIVE_PROMPTS = {"closed_short", "open_list"}
LIVE_RUNS = 6
MAX_TOKENS = 200


# --------------------------------------------------------------------------

def count_distinct(texts: list[str]) -> int:
    """TODO 4. How many genuinely different answers are in this list?

    Start with exact string equality, which is what a naive unit test would
    assert. Return the number of distinct strings.

    Then, before you move on, look at the strings themselves for the
    `open_list` cell and ask a harder question: how many are different in
    *wording* but identical in *meaning*? You cannot compute that here, and
    noticing that you cannot is the point. Week 10 spends the whole session
    on it.
    """
    return len(set(texts))


def summarize(cell_name: str, texts: list[str], latencies: list[float]) -> dict:
    return {
        "cell": cell_name,
        "n": len(texts),
        "distinct": count_distinct(texts),
        "mean_chars": int(statistics.mean(len(t) for t in texts)),
        "median_latency_s": round(statistics.median(latencies), 3),
        "min_latency_s": round(min(latencies), 3),
        "max_latency_s": round(max(latencies), 3),
    }


# --------------------------------------------------------------------------

def selected_cells(cells: dict, full: bool) -> dict:
    return {name: cell for name, cell in cells.items()
            if full or name.split("|", 1)[0] in LIVE_PROMPTS}


def from_replay(payload: dict, cells: dict) -> list[dict]:
    print(f"Recording: {payload['meta']['model']} on "
          f"{payload['meta']['machine']}, "
          f"{payload['meta']['recorded_at']}\n")
    rows = []
    for name, cell in cells.items():
        texts = [r["text"] for r in cell["runs"]]
        lats = [r["latency_s"] for r in cell["runs"]]
        rows.append(summarize(name, texts, lats))
    return rows


def from_live(cells: dict) -> list[dict]:
    from openai import OpenAI
    client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
    rows = []
    for name, cell in cells.items():
        prompt = cell["prompt"]
        temperature = cell["temperature"]
        runs = []
        for _ in range(LIVE_RUNS):
            t0 = time.perf_counter()
            reply = client.chat.completions.create(
                model=SMALL.name, temperature=temperature, max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}])
            elapsed = time.perf_counter() - t0
            choice = reply.choices[0]
            runs.append({
                "text": (choice.message.content or "").strip(),
                "latency_s": elapsed,
                "finish_reason": choice.finish_reason,
                "input_tokens": reply.usage.prompt_tokens,
                "output_tokens": reply.usage.completion_tokens,
            })
        summary = summarize(name, [run["text"] for run in runs],
                            [run["latency_s"] for run in runs])
        rows.append({**summary, "prompt": prompt, "temperature": temperature,
                     "runs": runs})
    return rows


# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", action="store_true",
                    help="read the shipped recording instead of calling")
    ap.add_argument("--full", action="store_true",
                    help="all four prompts at both temperatures")
    ap.add_argument("--out", type=Path, default=Path("artifacts/week01_variance.json"),
                    help="destination for the measurement JSON")
    args = ap.parse_args()

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cells = selected_cells(fixture["cells"], args.full)
    if args.replay:
        rows = from_replay(fixture, cells)
        result = {"source": "replay", "conditions": fixture["meta"], "rows": rows}
    else:
        conditions = {
            "run_date": datetime.now(timezone.utc).isoformat(),
            "model": SMALL.name,
            "endpoint": "local Ollama",
            "platform": platform.platform(),
            "concurrent_requests": 1,
            "max_output_tokens": MAX_TOKENS,
            "runs_per_cell": LIVE_RUNS,
        }
        rows = from_live(cells)
        result = {"source": "live", "conditions": conditions, "rows": rows}

    print(f"{'cell':<24} {'distinct':>10} {'chars':>7} {'median s':>10}")
    print("-" * 54)
    for r in rows:
        print(f"{r['cell']:<24} {r['distinct']:>7}/{r['n']} "
              f"{r['mean_chars']:>7} {r['median_latency_s']:>10.2f}")

    write_json(args.out, result)

    # TODO 5. Compare the recording against your own machine.
    #
    #   Run this file twice, once with --replay and once without, and put
    #   the two `distinct` columns side by side.
    #
    #   Three questions to answer in DECISIONS.md:
    #     a. At temperature 0, how many distinct answers did you get? Does
    #        your machine agree with the recording?
    #     b. At temperature 1.0, one of the two cells still returns a single
    #        distinct answer. Which one, and why that one? The answer is not
    #        "the temperature did not work".
    #     c. A unit test asserting exact string equality would pass on some
    #        of these cells and fail on others. Name which, and say what
    #        that tells you about testing this system.

    # TODO 6. Then write down the one sentence that carries into week 10.
    #
    #   You will be tempted to write "the model is random". Resist it, the
    #   evidence above does not say that. Write instead what the evidence
    #   does say about when you can and cannot rely on repeating an output.
    #   Week 10 will ask you to find this sentence again.

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
