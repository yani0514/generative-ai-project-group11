"""Week 9 invoice reader. The app extracts identity and amounts in separate calls.

The course recordings include successful six-field reads. Earlier probes also
produced unusable content inside successful HTTP responses. The same guard
validates both architectures.
"""

from __future__ import annotations

import base64
import io
import http.client
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

if __package__:
    from .perturb import apply_variant
else:
    from perturb import apply_variant

MODEL = "qwen3-vl:4b"
ENDPOINT = "http://127.0.0.1:11434/api/chat"
TIMEOUT_S = 300
MAX_OUTPUT_TOKENS = 1024

SYSTEM = (
    "You read Luxembourg invoices. Return each requested field exactly as it "
    "is printed on the page, as a string, including any spaces used as "
    "thousands separators. If a field is NOT PRESENT on the page, return null "
    "for it. Never guess a value that is not printed."
)


@dataclass
class VisionResult:
    """One call. `failure` is None only when the result is usable."""

    doc: str
    group: str
    variant: str
    fields: dict[str, str | None] = field(default_factory=dict)
    failure: str | None = None
    elapsed_s: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    done_reason: str = ""
    raw_content: str = ""

    @property
    def ok(self) -> bool:
        return self.failure is None


def encode(path: Path, variant: str = "clean") -> str:
    """Base64 PNG of the image after one named degradation."""
    buf = io.BytesIO()
    apply_variant(path, variant).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def flat_schema(fields: list[str]) -> dict:
    """Flat, nullable, and required. Nested schemas fail on this model."""
    return {"type": "object",
            "properties": {f: {"type": ["string", "null"]} for f in fields},
            "required": list(fields)}


def guard(content: str, thinking: str, done_reason: str,
          fields: list[str]) -> tuple[dict | None, str | None]:
    """Accept an exact flat extraction with at least one usable value."""
    if done_reason == "length":
        return None, "generation reached its length limit"
    if done_reason != "stop":
        return None, "generation did not finish normally"
    if not isinstance(content, str) or not content.strip():
        return None, "empty content with thinking" if thinking else "empty content"
    try:
        values = json.loads(content)
    except ValueError:
        return None, "invalid JSON content"
    if not isinstance(values, dict) or set(values) != set(fields):
        return None, "unexpected or missing fields"
    if any(v is not None and not isinstance(v, str) for v in values.values()):
        return None, "field values must be strings or null"
    if not any(v and v.strip() for v in values.values()):
        return None, "every field is blank or null"
    return values, None


def read_group(image_path: Path, group: str, fields: list[str],
               variant: str = "clean", replay: "Fixture | None" = None,
               record: "Fixture | None" = None,
               system: str | None = None, prompt: str | None = None
               ) -> VisionResult:
    """Extract the requested fields using the local model or a recorded response."""
    path = Path(image_path)
    out = VisionResult(path.stem, group, variant)
    if replay is not None:
        hit = replay.get(out.doc, group, variant)
        if hit is None:
            out.failure = "missing recorded response"
            return out
        if hit.ok:
            values, hit.failure = guard(hit.raw_content, "", hit.done_reason, fields)
            hit.fields = values or {}
        return hit

    started = time.monotonic()
    try:
        body = {"model": MODEL, "stream": False, "format": flat_schema(fields),
                "options": {"temperature": 0.0, "num_ctx": 8192, "num_predict": MAX_OUTPUT_TOKENS},
                "messages": [
                    {"role": "system", "content": system or SYSTEM},
                    {"role": "user", "images": [encode(path, variant)],
                     "content": prompt or "Read these fields: " + ", ".join(fields)}]}
        request = urllib.request.Request(
            ENDPOINT, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            data = json.load(response)
        if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
            raise ValueError("invalid response envelope")
        message = data["message"]
        out.prompt_tokens = int(data.get("prompt_eval_count", 0))
        out.output_tokens = int(data.get("eval_count", 0))
        out.done_reason = data.get("done_reason", "")
        out.raw_content = message.get("content") or ""
        values, out.failure = guard(out.raw_content, message.get("thinking", ""),
                                    out.done_reason, fields)
        out.fields = values or {}
    except (OSError, ValueError, TypeError, Image.DecompressionBombError,
            http.client.HTTPException) as exc:
        # Keep malformed documents and failed HTTP reads visible as stage results.
        out.failure = f"vision read failed ({type(exc).__name__})"
    out.elapsed_s = time.monotonic() - started
    if record is not None:
        record.put(out)
    return out


def read_naive(image_path: Path, fields: list[str], variant: str = "clean",
               replay: "Fixture | None" = None,
               record: "Fixture | None" = None) -> VisionResult:
    """The obvious implementation: ask for all six fields in one call.

    This is here to be run and compared, not to be used. It is what everyone
    writes first, it is what the lecture's example looks like, and on this
    model it fails three ways that a naive caller reports as success. Block 2
    runs it beside `read_group` so the difference is a number rather than an
    assertion.
    """
    return read_group(image_path, "naive", fields, variant=variant,
                      replay=replay, record=record)


# --------------------------------------------------------------------------
# Replay. Vision calls are slow, so a recorded run is what makes the lab
# fit in ninety minutes. Keyed on what varies: doc, group, variant.
# --------------------------------------------------------------------------

class Fixture:
    """A recorded set of vision calls, keyed by (doc, group, variant)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: dict[str, dict] = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if line.strip():
                    row = json.loads(line)
                    self.entries[self._key(row["doc"], row["group"],
                                           row["variant"])] = row

    @staticmethod
    def _key(doc: str, group: str, variant: str) -> str:
        return f"{doc}|{group}|{variant}"

    def get(self, doc: str, group: str, variant: str) -> VisionResult | None:
        row = self.entries.get(self._key(doc, group, variant))
        if row is None:
            return None
        return VisionResult(**{k: v for k, v in row.items()
                               if k in VisionResult.__dataclass_fields__})

    def has(self, doc: str, group: str, variant: str) -> bool:
        return self._key(doc, group, variant) in self.entries

    def put(self, result: VisionResult) -> None:
        row = {"doc": result.doc, "group": result.group,
               "variant": result.variant,
               "fields": result.fields, "failure": result.failure,
               "elapsed_s": round(result.elapsed_s, 2),
               "prompt_tokens": result.prompt_tokens,
               "output_tokens": result.output_tokens,
               "done_reason": result.done_reason,
               "raw_content": result.raw_content}
        self.entries[self._key(result.doc, result.group,
                               result.variant)] = row
        # Appended immediately rather than at the end, so a run that is
        # interrupted keeps everything it already paid for.
        with self.path.open("a") as fh:
            fh.write(json.dumps(row) + "\n")


def find_fixture(name: str = "vision_runs.jsonl") -> Path:
    """Look where the lab is, then where the student copied the script."""
    here = Path(__file__).resolve()
    for base in (here.parent, here.parent.parent, Path.cwd(),
                 Path.cwd().parent):
        candidate = base / "fixtures" / name
        if candidate.exists():
            return candidate
    return here.parent.parent / "fixtures" / name
