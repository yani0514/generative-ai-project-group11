"""Degradations, and the vocabulary the whole session uses to name a run.

A variant is a string like `clean`, `scale=0.4`, or `blur=2.0`. It names one
image transformation, it is what the fixture is keyed on, and it is what goes
into DECISIONS.md beside the number it produced. One string, one condition,
so a result can never lose the conditions that produced it.

Downscaling alone turns out not to break this model, which is worth knowing
before you build a brittleness experiment on it. `WEEK09_FINDINGS.md` has the
table. Real documents arrive compressed, blurred, and skewed, so those are
here too.
"""

from __future__ import annotations

import io
import math
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

# The sweep the lab ships a fixture for. Ordered from gentlest to harshest,
# which is the order a curve wants to be read in.
SWEEP = ["clean", "scale=0.6", "scale=0.4",
         "scale=0.4+jpeg=20", "scale=0.4+blur=1.0", "scale=0.4+rotate=4"]


# Bound dimensions before allocating resized, rotated or decoded rasters.
MAX_PIXELS = 50_000_000
MAX_EDGE = 32_768


def _check_size(width: int, height: int) -> None:
    if max(width, height) > MAX_EDGE or width * height > MAX_PIXELS:
        raise ValueError(f"image exceeds {MAX_PIXELS:,} pixels or a {MAX_EDGE:,}-pixel edge")


def _parse_steps(variant: str) -> list[tuple[str, tuple[float, ...]]]:
    parts = variant.split("+")
    if len(variant) > 256 or len(parts) > 8:
        raise ValueError("use at most eight image transforms and 256 characters")
    steps = []
    for part in parts:
        name, sep, arg = part.strip().partition("=")
        if name == "clean" and not sep:
            steps.append((name, ()))
            continue
        if name not in ("scale", "jpeg", "blur", "rotate", "occlude"):
            raise ValueError(f"unknown image transform {name!r}")
        try:
            values = tuple(float(v) for v in arg.split(","))
        except ValueError as exc:
            raise ValueError(f"{name} requires numeric values") from exc
        count = 4 if name == "occlude" else 1
        if len(values) != count or not all(math.isfinite(v) for v in values):
            expected = "a finite number" if count == 1 else "four finite numbers"
            raise ValueError(f"{name} requires {expected}")
        first = values[0]
        if name == "scale" and not 0 < first <= 4:
            raise ValueError("scale must be greater than zero and at most 4")
        if name == "jpeg" and not (first.is_integer() and 1 <= first <= 100):
            raise ValueError("JPEG quality must be an integer from 1 to 100")
        if name == "blur" and not 0 <= first <= 64:
            raise ValueError("blur radius must be between 0 and 64 pixels")
        if name == "rotate" and abs(first) > 360:
            raise ValueError("rotation must be between -360 and 360 degrees")
        if name == "occlude":
            left, top, right, bottom = values
            if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
                raise ValueError("occlusion requires an ordered rectangle within the page")
        steps.append((name, values))
    return steps


def validate_variant(variant: str) -> str:
    """Check all transform names and numeric arguments before processing an invoice."""
    _parse_steps(variant)
    return variant


def apply_variant(source: str | Path, variant: str) -> Image.Image:
    """Apply the transforms left to right, allowing phone photographs with EXIF rotation."""
    steps = _parse_steps(variant)
    with Image.open(source) as opened:
        _check_size(*opened.size)
        img = ImageOps.exif_transpose(opened).convert("RGB")
    for name, args in steps:
        if name == "clean":
            continue
        amount = args[0]
        if name == "scale":
            width = max(1, int(img.width * amount))
            height = max(1, int(img.height * amount))
            _check_size(width, height)
            img = img.resize((width, height))
        elif name == "jpeg":
            with io.BytesIO() as data:
                img.save(data, format="JPEG", quality=int(amount))
                data.seek(0)
                with Image.open(data) as decoded:
                    img = decoded.convert("RGB")
        elif name == "blur":
            img = img.filter(ImageFilter.GaussianBlur(radius=amount))
        elif name == "rotate":
            angle = math.radians(amount)
            sin, cos = abs(math.sin(angle)), abs(math.cos(angle))
            # Pillow expands to the enclosing pixel grid. Round outwards.
            _check_size(math.ceil(img.width * cos + img.height * sin) + 2,
                        math.ceil(img.width * sin + img.height * cos) + 2)
            img = img.rotate(amount, expand=True, fillcolor="white", resample=Image.Resampling.BICUBIC)
        else:
            left, top, right, bottom = args
            box = (int(left * img.width), int(top * img.height),
                   int(right * img.width), int(bottom * img.height))
            if box[0] < box[2] and box[1] < box[3]:
                img.paste((20, 20, 20), box)
    return img


def describe(variant: str) -> str:
    """One line of run conditions, for the report."""
    return {
        "clean": "the original input image, no added degradation",
        "scale=0.6": "60 percent linear scale",
        "scale=0.4": "40 percent linear scale",
        "scale=0.4+jpeg=20": "40 percent scale, then JPEG quality 20",
        "scale=0.4+blur=1.0": "40 percent scale, then a 1 pixel blur",
        "scale=0.4+rotate=4": "40 percent scale, then rotated 4 degrees",
    }.get(variant, variant)
