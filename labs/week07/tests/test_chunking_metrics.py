from types import SimpleNamespace

import pytest

from labs.week07.starter.chunking import Chunk, chunk_sections
from labs.week07.starter.corpus_loader import Section
from labs.week07.starter.metrics import rank_of_first_gold, recall_at_k, score


def test_heading_stride_coverage_and_ids():
    a = Section("D", "Title", "Where", "0123456789")
    b = Section("D", "Title", "Where", "xy")
    other = Section("E", "Other title", "Where", " ")
    chunks = chunk_sections([a, b, other], size=4, overlap=1)
    assert [c.text for c in chunks] == ["Where\n0123", "Where\n3456", "Where\n6789", "Where\nxy"]
    assert all(c.key == a.key and c.section_key == a.section_key for c in chunks)
    assert len({c.chunk_id for c in chunks}) == 4
    assert chunks == chunk_sections([a, b], size=4, overlap=1)
    extra = Section("F", "Title", "Where", "more")
    assert chunk_sections([extra, a, b], 4, 1)[1:] == chunks
    assert chunk_sections([], 4, 0) == []
    assert [c.text for c in chunk_sections([a], 6, 0)] == ["Where\n012345", "Where\n6789"]


@pytest.mark.parametrize("size,overlap", [(0, 0), (3, -1), (3, 3), (2, 3), (3.5, 1)])
def test_invalid_chunk_configuration(size, overlap):
    with pytest.raises(ValueError):
        chunk_sections([], size, overlap)


def test_section_recall_by_hand():
    # Two gold sections. Three hits for A still cover only half the evidence.
    ranked = [Chunk(str(i), doc, heading, "") for i, (doc, heading) in enumerate(
        [("other", "A"), ("doc", "A"), ("doc", "A"), ("doc", "A"), ("doc", "C"), ("doc", "B")])]
    q = SimpleNamespace(qid="manual", gold_sections=("doc::A", "doc::B", "doc::A"))
    assert score(ranked, q).rank == 2
    assert recall_at_k(ranked, q, 5) == 0.5
    assert recall_at_k(ranked, q, 6) == 1.0
    assert recall_at_k(ranked, q, 0) == recall_at_k(ranked, q, -1) == 0.0
    assert rank_of_first_gold(ranked[:1], q) is None
    q.gold_sections = ()
    assert rank_of_first_gold(ranked, q) is None and recall_at_k(ranked, q) == 0.0
