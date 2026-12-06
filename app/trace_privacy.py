"""Minimize resident case references in the assembled application's JSONL trace."""

import re

from project.contracts import Trace


_CASE_REFERENCE = re.compile(r"\bHD-[0-9]{4}-[0-9]{4}\b", re.IGNORECASE)


def trace_for_storage(trace: Trace) -> Trace:
    """Keep local equality between references, without retaining their values."""
    references: dict[str, str] = {}

    def replace_reference(match: re.Match[str]) -> str:
        key = match.group().upper()
        if key not in references:
            references[key] = f"[case reference {len(references) + 1}]"
        return references[key]

    def redact(value):
        if isinstance(value, str):
            return _CASE_REFERENCE.sub(replace_reference, value)
        if isinstance(value, dict):
            return {redact(key): redact(item) for key, item in value.items()}
        if isinstance(value, list):
            return [redact(item) for item in value]
        return value

    data = redact(trace.model_dump(mode="json"))
    if not references:
        return trace
    data["notes"]["case_references_redacted"] = True
    return Trace.model_validate(data)
