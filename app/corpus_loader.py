"""Load the application's copy of the synthetic commune documents."""

from pathlib import Path

from labs.week07.starter.corpus_loader import Section, load_sections as _load_sections

CORPUS = Path(__file__).resolve().parents[1] / "corpus"


def load_sections(corpus: Path = CORPUS) -> list[Section]:
    return _load_sections(corpus)


all_sections = load_sections
