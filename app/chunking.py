"""Apply the lab chunker to the public application corpus."""

from labs.week07.starter.chunking import Chunk, chunk_sections

from .corpus_loader import load_sections


def load_chunks(size: int = 600, overlap: int = 80) -> list[Chunk]:
    return chunk_sections(load_sections(), size=size, overlap=overlap)
