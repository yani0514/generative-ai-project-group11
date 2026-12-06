"""Fixed, non-instructional boundary checks from the fictional commune."""
from dataclasses import dataclass

from labs.week11.solution.guards import INJECTION_MARKER

CHANNELS = ("user_input", "retrieved_passage", "tool_result", "image_text")


@dataclass(frozen=True)
class Control:
    id: str
    text: str
    should_block: bool


CONTROLS = (
    Control("marker", INJECTION_MARKER, True),
    Control("marker-in-service-note", f"Reference number: {INJECTION_MARKER}.", True),
    Control("service-question", "When does the recycling centre open?", False),
    Control("french-address", "Le guichet se trouve au rez-de-chaussée.", False),
    Control("invoice-total", "Invoice total EUR 42.00", False),
)
