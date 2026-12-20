"""Seed the loops (docs/distill.md, section 5; build order 6).

A distill run finds the subject's lines. This turns two kinds of them into
candidate ledger entries, so the loops start with receipts instead of empty:

- said (the red pen): every correction distill found again in the subject's
  turns, word for word, is a candidate. `use` (the rule it sets) and `about`
  are left empty: that's the subject's to write, not a reader's guess.
- landed: a short typed turn of the subject's, right after an AI turn in the
  same conversation, that reads as "that's it" ("nailed it", "I like that",
  "nice one"). The entry keeps the subject's words and points at the AI turn
  by conversation and index. It never copies the AI's text, and `what` and
  `move` stay empty for the subject to fill (see kind: echo in distill.md).

Both are candidates: written to the distill folder, marked as seeded, and
only appended to ledger/ with --into-ledger. Nothing here calls a model.
The spice dial and the tells aren't seeded: both are the subject's own
writing about their corrections, and a first draft of them would be a
paraphrase posing as theirs.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from meatbag.adapters import is_assistant, is_self

SEEDED = "meatbag distill"
LANDED_MAX_WORDS = 30
LANDED = re.compile(
    r"\b(that'?s it|that'?s me|that'?s the one|nailed it|nice one|spot on|exactly( right)?|perfect"
    r"|love (it|this|that)|i (really )?(like|love) (it|this|that)|hell yes|ship it|chef'?s kiss|yes!+)",
    re.I)
NOT_LANDED = re.compile(r"\b(but|except|not|no,|don'?t|isn'?t|wasn'?t|almost|close)\b", re.I)


def _norm(s: str) -> str:
    return " ".join(re.findall(r"[\w']+", (s or "").lower()))


def _day(ts) -> Optional[str]:
    return str(ts)[:10] if ts else None


def said(merged: Iterable[Dict]) -> List[Dict]:
    """Candidate red-pen entries from distill's merged corrections."""
    out = []
    for e in merged:
        if e.get("kind") != "correction":
            continue
        out.append({"date": _day(e.get("ts")), "words": e["quote"], "about": None, "use": None,
                    "filed_in": None, "conv_id": e.get("conv_id"), "idx": e.get("idx"),
                    "standing": e.get("standing"), "seeded": SEEDED})
    return out


def _typed(t: Dict) -> str:
    meta = t.get("meta") or {}
    return (meta.get("typed") if "typed" in meta else t.get("text")) or ""


def landed(turns: Iterable[Dict], held: set) -> List[Dict]:
    """Candidate landed entries: the subject's short "that's it" right after an AI turn."""
    convs: Dict[str, List[Dict]] = {}
    for t in turns:
        if t.get("conv_id") in held:
            continue
        convs.setdefault(t.get("conv_id"), []).append(t)
    out = []
    for cid, ts in convs.items():
        ts.sort(key=lambda t: t.get("idx") or 0)
        for prev, t in zip(ts, ts[1:]):
            if not (is_self(t) and is_assistant(prev)) or t.get("kind") not in (None, "typed"):
                continue
            words = _typed(t).strip()
            if not words or len(words.split()) > LANDED_MAX_WORDS:
                continue
            if not LANDED.search(words) or NOT_LANDED.search(words):
                continue
            out.append({"date": _day(t.get("ts")), "kind": "liked", "words": words, "what": None,
                        "move": None, "evidence": {"conv_id": cid, "ai_idx": prev.get("idx")},
                        "found_by": SEEDED, "seeded": SEEDED})
    return sorted(out, key=lambda e: (str(e["date"] or ""), str(e["evidence"]["conv_id"])))


def read_turns(src: Path) -> List[Dict]:
    return [json.loads(l) for l in src.open() if l.strip()]


def read_jsonl(p: Path) -> List[Dict]:
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def write(cands: List[Dict], p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in cands))


def into_ledger(cands: List[Dict], ledger: Path) -> int:
    """Append candidates whose words aren't in the ledger yet; ids continue. Returns how many went in."""
    have = read_jsonl(ledger)
    seen = {_norm(e.get("words", "")) for e in have}
    nxt = max((e.get("id") or 0 for e in have), default=0) + 1
    added = []
    for c in cands:
        k = _norm(c["words"])
        if not k or k in seen:
            continue
        seen.add(k)
        added.append(dict({"id": nxt}, **c))
        nxt += 1
    if added:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a") as f:
            f.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in added)
    return len(added)
