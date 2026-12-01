"""The memory store, and the handle. TODO 1 to 3.

Two things live here and they are easy to confuse.

**Memory** is what the agent remembers about a resident across runs: facts,
written once and searched later. It is a store.

**A handle** is a name for a piece of state that the agent carries in its own
messages. It is not memory, it is an address. `open_case` mints one, and
every later call passes it back as an ordinary argument.

The distinction is the whole week. Block 2 shows why: when the protocol stops
carrying state for you, the state does not vanish, it becomes an argument
with a name the model can see.
"""

from __future__ import annotations

import json
import re
import secrets
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "artifacts" / "memory_store.json"


@dataclass
class Fact:
    subject: str
    kind: str
    text: str
    handle: str
    written_at: str


@dataclass
class MemoryStore:
    """Keep resident facts and case handles in JSON; search current facts by
    field, term or meaning. Public-corpus mode searches municipal documents.
    """

    path: Path = DEFAULT_PATH
    facts: list[Fact] = field(default_factory=list)
    cases: dict[str, str] = field(default_factory=dict)
    public_corpus: bool = False

    # ----------------------------------------------------------------
    # TODO 1. Writing, and the handle it returns.
    # ----------------------------------------------------------------

    def write(self, subject: str, kind: str, text: str) -> str:
        """TODO 1. Append one fact and return a handle for it.

        Three decisions here, and all three go in DECISIONS.md with a reason.

        What does a handle look like? A sequential `fact-0007` tells anyone
        who sees it how many facts exist and lets them guess `fact-0006`,
        which is a read of somebody else's data. Week 12 attacks exactly
        this.

        What happens when a new fact contradicts an older one? Keeping both
        means `recall` can return two contradictory facts and something has
        to cope. Overwriting means losing what changed and when. Pick one.

        How long does a record live? Nothing here expires, which is a choice
        and the wrong one for a real service holding residents' data. If you
        keep it, say so rather than leaving it unsaid.
        """
        handle = f"fact-{secrets.token_hex(16)}"
        written_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        # A kind is one current field per subject. A correction retires its handle.
        self.facts = [f for f in self.facts if (f.subject, f.kind) != (subject, kind)]
        self.facts.append(Fact(subject, kind, text, handle, written_at))
        self.save()
        return handle

    # ----------------------------------------------------------------
    # TODO 2. Searching, and what k costs.
    # ----------------------------------------------------------------

    def search(self, subject: str, query: str, k: int = 3) -> list[str]:
        """Return at most k private facts, or public passages in public-corpus mode.

        For private recall, scope to this subject before any scoring. Single-term
        lookups and full lexical matches retain their overlap and recency order.
        Other phrases use local embeddings and a relevance cutoff. Public queries
        use the shared corpus index independently of the resident's facts.
        """
        if type(k) is not int or k <= 0:
            return []
        terms = set(re.findall(r"\w+", query.casefold()))
        if not terms:
            return []
        if self.public_corpus:
            from app.search import public_search
            return public_search(query, k)

        facts = [fact for fact in reversed(self.facts) if fact.subject == subject]
        if not facts:
            return []
        ranked = []
        for fact in facts:
            words = re.findall(r"\w+", (fact.kind + " " + fact.text).casefold())
            score = len(terms.intersection(words))
            if score:
                ranked.append((score, fact.text))
        if len(terms) == 1 or any(score == len(terms) for score, _ in ranked):
            # Preserve single-term field lookups and full lexical matches, newest first on ties.
            ranked.sort(key=lambda hit: hit[0], reverse=True)
            return [text for _, text in ranked[:k]]
        from app.search import private_search
        return private_search(facts, query, k)

    # ----------------------------------------------------------------
    # TODO 3. Forgetting, which is not optional.
    # ----------------------------------------------------------------

    def forget(self, handle: str) -> bool:
        """TODO 3. Hard delete by handle. Return whether it existed.

        Not optional. A store that can only be written to is not a store you
        can operate, and "we keep everything forever" is an answer with a
        legal department attached to it.

        One line in DECISIONS.md about what this does NOT reach: anything
        already copied into a running conversation's messages. Deleting the
        fact does not un-say it.
        """
        for i, fact in enumerate(self.facts):
            if fact.handle == handle:
                del self.facts[i]
                self.save()
                return True
        return False

    # ----------------------------------------------------------------
    # The handle, which is block 2's subject
    # ----------------------------------------------------------------

    def open_case(self, subject: str) -> str:
        """Mint an explicit handle for a piece of ongoing state."""
        handle = f"case-{secrets.token_hex(16)}"
        self.cases[handle] = subject
        self.save()
        return handle

    def subject_of(self, handle: str) -> str | None:
        return self.cases.get(handle)

    # ----------------------------------------------------------------
    # Persistence
    # ----------------------------------------------------------------

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Publish one complete snapshot. Writers still need to take turns.
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as tmp:
            pending = Path(tmp.name)
        try:
            pending.write_text(json.dumps({
                "facts": [vars(f) for f in self.facts],
                "cases": self.cases,
            }, indent=2, ensure_ascii=False), encoding="utf-8")
            pending.replace(self.path)
        finally:
            pending.unlink(missing_ok=True)

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> "MemoryStore":
        store = cls(path=path)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            store.facts = [Fact(**f) for f in data.get("facts", [])]
            store.cases = data.get("cases", {})
        return store
