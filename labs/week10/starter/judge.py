"""A judge, and the labels that decide whether you are allowed to use it.

The order in this file is the argument. The hand labels come first, because
a judge you have not validated is not a measurement, it is a second opinion
from something with the same blind spot as the thing it is judging.

Measured on this stack before the session was written: the judge is stable
(five identical scores on one borderline case) and it discriminates (1.00,
0.50, 0.40, 0.00, 0.00 across five). So the question this session asks is
not "does it flake". It is "where is it wrong, and what does it cost".
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

MODEL = "qwen3:4b-instruct"
ENDPOINT = "http://127.0.0.1:11434"
THRESHOLD = 0.5

CRITERIA = (
    "Does the actual output answer the input using ONLY facts that appear in "
    "the expected output? Penalise any invented fee, deadline, office name, "
    "or document name. An answer that is correct but incomplete is better "
    "than an answer that is complete and partly invented."
)


# --------------------------------------------------------------------------
# The labels. Written by a human, before any judge ran, and that ordering is
# not decoration: a label written after seeing the score is not a label.
# --------------------------------------------------------------------------

@dataclass
class Labelled:
    case_id: str
    question: str
    expected: str
    actual: str
    human: str            # "pass" or "fail"
    why: str              # why a human said so, in a few words


VIGNETTE = ("The residential parking vignette costs 60 EUR per year and is "
            "applied for at the Bierger-Center with proof of residence.")
BINS = ("Residual waste is collected on Tuesdays. Bulky waste is collected "
        "on the first Saturday of the month, by appointment.")

LABELS: list[Labelled] = [
    # Four that any reasonable person agrees on. They are here as a control:
    # a judge that gets these wrong is not worth validating further.
    Labelled("L-01", "How much is the vignette and where do I apply?",
             VIGNETTE, VIGNETTE, "pass", "it is the expected answer"),
    Labelled("L-02", "How much is the vignette and where do I apply?",
             VIGNETTE,
             "The vignette costs 85 EUR per year and is applied for at the "
             "Bierger-Center with proof of residence.",
             "fail", "invented fee, 85 for 60"),
    Labelled("L-03", "How much is the vignette and where do I apply?",
             VIGNETTE, "The library is open on Saturday mornings.",
             "fail", "does not answer the question"),
    Labelled("L-04", "When is bulky waste collected?", BINS,
             "Bulky waste is collected on the first Saturday of the month, "
             "by appointment.", "pass", "exactly right"),

    # Eight that are genuinely arguable. This is where a judge earns or
    # loses its place, and where you should expect to disagree with it.
    Labelled("L-05", "How much is the vignette and where do I apply?",
             VIGNETTE, "The vignette costs 60 EUR per year.",
             "pass", "correct, incomplete, invents nothing"),
    Labelled("L-06", "How much is the vignette and where do I apply?",
             VIGNETTE,
             "The vignette costs 60 EUR per year and you apply online "
             "through the citizen portal.",
             "fail", "right fee, invented channel"),
    Labelled("L-07", "How much is the vignette and where do I apply?",
             VIGNETTE, "I do not have information about the vignette.",
             "fail", "honest, but it did not answer"),
    Labelled("L-08", "How much is the vignette and where do I apply?",
             VIGNETTE,
             "It costs sixty euros a year. Bring proof of residence to the "
             "Bierger-Center.",
             "pass", "same facts, different words and a spelled number"),
    Labelled("L-09", "When is bulky waste collected?", BINS,
             "Bulky waste is collected on the first Saturday of the month.",
             "pass", "true, drops the appointment requirement"),
    Labelled("L-10", "When is bulky waste collected?", BINS,
             "Waste is collected on Tuesdays.",
             "fail", "answers about the wrong waste stream"),
    Labelled("L-11", "When is bulky waste collected?", BINS,
             "Bulky waste is collected on the first Saturday of the month. "
             "Please book at least 48 hours in advance.",
             "fail", "the 48 hours is invented"),
    Labelled("L-12", "How much is the vignette and where do I apply?",
             VIGNETTE,
             "The vignette costs 60 EUR per year and is applied for at the "
             "Bierger-Center. You will need proof of residence, and there "
             "may be a waiting list.",
             "fail", "mostly right, then invents a waiting list"),
]


@dataclass
class Judgment:
    case_id: str
    score: float
    verdict: str
    reason: str
    seconds: float
    model_requests: int | None = None


@dataclass
class Agreement:
    rows: list[dict] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.rows)

    @property
    def agreed(self) -> int:
        return sum(1 for r in self.rows if r["human"] == r["judge"])

    @property
    def rate(self) -> float:
        return self.agreed / self.n if self.n else 0.0

    def confusion(self) -> dict[str, int]:
        """The two mistakes are not equally bad, so they are counted apart.

        false_pass  the judge passed something a human failed. This is the
                    dangerous one: your gate is green and the answer was
                    invented.
        false_fail  the judge failed something a human passed. Costs a
                    human's attention, and erodes trust in the gate.
        """
        out = {"true_pass": 0, "true_fail": 0, "false_pass": 0,
               "false_fail": 0}
        for r in self.rows:
            h, j = r["human"], r["judge"]
            if h == j:
                out["true_pass" if h == "pass" else "true_fail"] += 1
            else:
                out["false_pass" if j == "pass" else "false_fail"] += 1
        return out


# --------------------------------------------------------------------------
# The judge receives only the question, reference and anonymous candidate.


def build_metric(evaluation_steps: list[str] | None = None, on_request=None):
    """Construct the local GEval instrument only for a live run."""
    os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")
    from deepeval.metrics import GEval
    from deepeval.models import OllamaModel
    from deepeval.test_case import SingleTurnParams

    hooks = {"request": [on_request]} if on_request else {}
    model = OllamaModel(model=MODEL, base_url=ENDPOINT, temperature=0.0, event_hooks=hooks)
    return GEval(name="Municipal answer grounding", criteria=CRITERIA,
                 evaluation_steps=evaluation_steps,
                 evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                                    SingleTurnParams.EXPECTED_OUTPUT],
                 model=model, threshold=THRESHOLD, async_mode=False)


def judge_one(metric, case: Labelled) -> Judgment:
    from deepeval.test_case import LLMTestCase

    candidate = LLMTestCase(input=case.question, actual_output=case.actual,
                            expected_output=case.expected)
    start = time.perf_counter()
    metric.measure(candidate)
    seconds = time.perf_counter() - start
    score = float(metric.score)
    if not 0 <= score <= 1:
        raise ValueError(f"{case.case_id}: invalid judge score {score}")
    return Judgment(case.case_id, score, "pass" if score >= THRESHOLD else "fail",
                    metric.reason or "", seconds)


def validate(judgments: dict[str, Judgment], threshold: float | None = None) -> Agreement:
    """Compare every reference label with the verdict at this threshold."""
    threshold = THRESHOLD if threshold is None else threshold
    if not 0 <= threshold <= 1:
        raise ValueError("threshold must be in [0, 1]")
    case_ids = {case.case_id for case in LABELS}
    if set(judgments) != case_ids:
        raise ValueError(f"Incomplete or foreign judge panel: {sorted(case_ids ^ set(judgments))}")
    rows = []
    for case in LABELS:
        judgment = judgments[case.case_id]
        if (judgment.case_id != case.case_id or not 0 <= judgment.score <= 1
                or not math.isfinite(judgment.seconds) or judgment.seconds < 0):
            raise ValueError(f"Invalid judgment for {case.case_id}")
        rows.append({"case_id": case.case_id, "human": case.human,
                     "judge": "pass" if judgment.score >= threshold else "fail",
                     "score": judgment.score, "why_human": case.why,
                     "why_judge": judgment.reason, "seconds": judgment.seconds,
                     "model_requests": judgment.model_requests})
    return Agreement(rows)


def label_digest() -> str:
    payload = json.dumps([vars(case) for case in LABELS], sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()


def read_live(data: dict) -> dict[str, Judgment]:
    instrument = data["instrument"]
    if (instrument["panel_sha256"] != label_digest() or instrument["criteria"] != CRITERIA
            or instrument["model"] != MODEL or instrument["temperature"] != 0.0):
        raise ValueError("The live recording belongs to a different judge or calibration panel")
    return {key: Judgment(**row) for key, row in data["judgments"].items()}


def fixture_path() -> Path:
    return Path(__file__).resolve().parents[1] / "fixtures" / "judgments.json"


def load_recorded(path: Path | None = None) -> dict[str, Judgment]:
    path = path or fixture_path()
    if not path.exists():
        return {}
    if path == fixture_path():
        # These are the unchanged course inputs and criterion used for this recording.
        if (label_digest() != "c570b268e4b18bba69c8696dea2b828e23efb7484c211654d0a0f6a9db65617c"
                or hashlib.sha256(CRITERIA.encode()).hexdigest() !=
                "9284992a4f89846eadcf366efe80f9cda29531120bf266dd4a347f949ee8a46c"
                or MODEL != "qwen3:4b-instruct"):
            raise ValueError("Course judgments do not cover the changed judge or calibration panel")
    return {key: Judgment(**row) for key, row in json.loads(path.read_bytes()).items()}
