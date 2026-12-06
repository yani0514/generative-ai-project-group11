"""Week 9 invoice extraction used by the assembled help desk."""
import hashlib
import json
from pathlib import Path

from labs.week09.starter.perturb import validate_variant
from labs.week09.starter.vision import (
    MAX_OUTPUT_TOKENS, MODEL, Fixture, VisionResult, find_fixture, read_group,
)

__all__ = ["MAX_OUTPUT_TOKENS", "MODEL", "Fixture", "VisionResult", "find_fixture",
           "matches_course_image", "read_group", "validate_variant"]


def matches_course_image(image: Path) -> bool:
    manifest = json.loads(find_fixture("image_sha256.json").read_bytes())
    digest = manifest.get(image.name)
    if not digest or not image.is_file():
        return False
    with image.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest
