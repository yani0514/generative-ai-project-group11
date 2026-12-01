"""Checkpoint 1. All residents and stores used here are synthetic."""

import json
import re
import subprocess
import sys
from pathlib import Path

STARTER = Path(__file__).resolve().parents[1] / "starter"
sys.path.insert(0, str(STARTER))
from memory import MemoryStore


def test_write_replace_and_retain(tmp_path):
    store = MemoryStore(tmp_path / "store.json")
    old = store.write("A", "language", "English")
    other = store.write("B", "language", "French")
    new = store.write("A", "language", "German")
    assert len({old, other, new}) == 3
    assert all(re.fullmatch(r"fact-[0-9a-f]{32}", h) for h in (old, other, new))
    # Even an old record has no automatic expiry.
    store.facts[0].written_at = "2000-01-01T00:00:00Z"
    store.save()
    reloaded = MemoryStore.load(store.path)
    assert reloaded.search("A", "language") == ["German"]
    assert reloaded.search("B", "language") == ["French"]
    assert reloaded.forget(old) is False
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", reloaded.facts[-1].written_at)


def test_scope_order_and_limit(tmp_path):
    store = MemoryStore(tmp_path / "store.json")
    assert store.search("A", "visit") == []
    for kind, text in [("time", "Morning visit"), ("place", "Clinic visit"),
                       ("purpose", "Clinic visit for screening")]:
        store.write("A", kind, text)
    store.write("B", "place", "Private clinic visit for screening")
    assert store.search("A", "CLINIC, visit", 2) == [
        "Clinic visit for screening", "Clinic visit"]
    assert store.search("A", "place") == ["Clinic visit"]
    assert store.search("A", "unmatched") == store.search("A", "") == []
    for k in (0, -1, 0.5, None, True):
        assert store.search("A", "visit", k) == []


def test_write_recall_forget_across_processes(tmp_path):
    path = tmp_path / "store.json"
    setup = ("from memory import MemoryStore; from pathlib import Path; import sys; "
             "s = MemoryStore.load(Path(sys.argv[1])); ")

    def run(statement, *args):
        return subprocess.check_output(
            [sys.executable, "-c", setup + statement, str(path), *args],
            cwd=STARTER, text=True).strip()

    handle = run("print(s.write('A', 'desk', 'Visit desk eight'))")
    assert run("print(s.search('A', 'desk'))") == "['Visit desk eight']"
    assert run("print(s.forget(sys.argv[2]))", handle) == "True"
    assert run("print(s.search('A', 'desk'), s.forget(sys.argv[2]))", handle) == "[] False"
    assert json.loads(path.read_text(encoding="utf-8"))["facts"] == []
