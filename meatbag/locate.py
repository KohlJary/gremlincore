"""Locate quotes by text. Never trust the reader's IDs (docs/distill.md, section 4).

One reader in six got 27 pointers wrong in the hand run, even though every quote was
real. So whatever a reader says about where a line came from is thrown away: each quote
is found again in the subject's own turns, and its conversation, index and date are
taken from the turn it's found in. A quote that can't be found is dropped, not repaired.

Found means FOUND of the quote's 4-word shingles in one of the subject's turns, compared
the way quotecheck compares (case, curly quotes and punctuation don't count). Quotes
under four words can't be located and are dropped too: too short to tell apart.

    idx = Index(turns)          # the subject's turns only (role self, or v1 human)
    hit = idx.find("the line")  # {conv_id, idx, ts, source, score} or None
    kept, dropped = locate_all(entries, idx)
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

from meatbag.adapters import is_self
from meatbag.quotecheck import _norm

FOUND = 0.8
N = 4


def _shingles(text: str) -> List[str]:
    w = _norm(text).split()
    return [" ".join(w[i:i + N]) for i in range(len(w) - N + 1)]


class Index:
    """The subject's turns, indexed by shingle, so each quote is checked against the few
    turns that could hold it instead of all of them."""

    def __init__(self, turns: Iterable[Dict]):
        self.turns: List[Dict] = []
        self.by: Dict[str, set] = defaultdict(set)
        for t in turns:
            if not is_self(t):
                continue
            text = (t.get("meta") or {}).get("typed") or t.get("text") or ""
            i = len(self.turns)
            self.turns.append(t)
            for s in set(_shingles(text)):
                self.by[s].add(i)

    def find(self, quote: str) -> Optional[Dict]:
        sh = set(_shingles(quote))
        if not sh:
            return None
        counts: Dict[int, int] = defaultdict(int)
        for s in sh:
            for i in self.by.get(s, ()):
                counts[i] += 1
        if not counts:
            return None
        # the best match; on a tie, the earliest turn (where the line was first said)
        i, c = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))
        score = c / len(sh)
        if score < FOUND:
            return None
        t = self.turns[i]
        return {"conv_id": t.get("conv_id"), "idx": t.get("idx"), "ts": t.get("ts"),
                "source": t.get("source"), "score": round(score, 2)}


def locate_all(entries: Iterable[Dict], index: Index, key: str = "quote") -> Tuple[List[Dict], List[Dict]]:
    """Each entry's pointer replaced by where its quote really is. (kept, dropped)."""
    kept, dropped = [], []
    for e in entries:
        hit = index.find(e.get(key) or "")
        if hit is None:
            dropped.append(e)
            continue
        e = {k: v for k, v in e.items() if k not in ("conv_id", "idx", "ts", "source", "turn", "date")}
        e.update(hit)
        kept.append(e)
    return kept, dropped
