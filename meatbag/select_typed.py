"""select: only what you typed (docs/distill.md, section 2).

Reads data/turns.jsonl and writes data/selected.jsonl: every turn, nothing dropped, with
`kind` filled in for your own turns, and `meta.typed` holding just the lines you typed.

  - **echo**: the turn mostly repeats the AI's turn before it (an AI draft pasted back,
    then praised). This is the biggest single source of fake signature lines: it reads
    like you, and it's the AI's.
  - **paste**: someone else's words in your clipboard: the filters' paste rules (very
    long turns, long Markdown, a code fence opening the turn, you written about in the
    third person, many short lines like lyrics or a terminal).
  - **quote**: most of the turn is quoted (lines starting with ">").
  - **typed**: the rest.

Then line by line, since dropping whole turns threw good lines away: from a typed turn,
quoted lines, fenced code and lines that echo the AI's last turn are taken out of
`meta.typed`; a turn whose lines were all taken out becomes the kind that took most of
them. Other people's and the assistant's turns keep `kind` empty: they're context, and
never the subject's words.

Voices: a turn you confirmed is someone else's (meatbag voices decide) becomes role
"other" here, before anything else reads it. Turns nobody decided stay yours.

  meatbag select [-i data/turns.jsonl] [-o data/selected.jsonl]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Set

from gremlincore.home import root
from meatbag import work_guard
from meatbag.adapters import is_assistant, is_self
from meatbag.filters import is_paste

SHINGLE = 5          # words per shingle
ECHO_TURN = 0.6      # this share of a turn's shingles found in the AI's last turn: an echo
ECHO_LINE = 0.6
MIN_WORDS = 8        # shorter than this, overlap says nothing
QUOTE_SHARE = 0.6
_WORD = re.compile(r"[\w']+")
_FENCE = re.compile(r"^\s*```")


def _words(text: str) -> List[str]:
    return [w.lower() for w in _WORD.findall(text)]


def shingles(text: str, n: int = SHINGLE) -> Set[tuple]:
    w = _words(text)
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def overlap(text: str, source: Set[tuple]) -> Optional[float]:
    """The share of text's shingles found in source, or None when text is too short to say."""
    if len(_words(text)) < MIN_WORDS or not source:
        return None
    sh = shingles(text)
    return len(sh & source) / len(sh) if sh else None


def split_lines(text: str, prev_ai: Set[tuple]) -> Dict[str, List[str]]:
    """Each line of a turn, sorted into typed / quote / code / echo."""
    out: Dict[str, List[str]] = {"typed": [], "quote": [], "code": [], "echo": []}
    fenced = False
    for line in text.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            out["code"].append(line)
            continue
        if fenced:
            out["code"].append(line)
        elif line.lstrip().startswith(">"):
            out["quote"].append(line)
        elif (overlap(line, prev_ai) or 0) >= ECHO_LINE:
            out["echo"].append(line)
        else:
            out["typed"].append(line)
    return out


def classify(t: Dict, prev_ai: Set[tuple], owner: Optional[str] = None) -> Dict:
    """The turn with kind and meta.typed filled in (your turns only)."""
    t = dict(t, meta=dict(t.get("meta") or {}))
    if not is_self(t):
        return t
    text = t.get("text") or ""
    whole = overlap(text, prev_ai)
    if whole is not None and whole >= ECHO_TURN:
        t["kind"], t["meta"]["typed"] = "echo", ""
        t["meta"]["echo_share"] = round(whole, 2)
        return t
    if is_paste(text, owner):
        t["kind"], t["meta"]["typed"] = "paste", ""
        return t
    lines = split_lines(text, prev_ai)
    nonblank = [l for l in text.splitlines() if l.strip()]
    quoted = [l for l in lines["quote"] if l.strip()]
    if nonblank and len(quoted) / len(nonblank) >= QUOTE_SHARE:
        t["kind"], t["meta"]["typed"] = "quote", "\n".join(lines["typed"]).strip()
        return t
    typed = "\n".join(lines["typed"]).strip()
    if not typed:
        taken = max(("quote", "code", "echo"), key=lambda k: len([l for l in lines[k] if l.strip()]))
        t["kind"] = {"quote": "quote", "code": "paste", "echo": "echo"}[taken]
    else:
        t["kind"] = "typed"
    t["meta"]["typed"] = typed
    dropped = {k: len([l for l in lines[k] if l.strip()]) for k in ("quote", "code", "echo")}
    if any(dropped.values()):
        t["meta"]["lines_out"] = {k: v for k, v in dropped.items() if v}
    return t


def select(turns: Iterable[Dict], owner: Optional[str] = None,
           decided: Optional[Dict[str, str]] = None, graph: Optional[Dict] = None) -> Iterator[Dict]:
    """Every turn, in order, your own classified against the AI turn just before it. Turns
    you confirmed are another voice's (meatbag voices) leave your mouth first."""
    from meatbag.voices import apply
    prev_ai: Set[tuple] = set()
    conv = None
    for t in turns:
        if decided:
            t = apply(t, decided, graph)
        if t.get("conv_id") != conv:
            conv, prev_ai = t.get("conv_id"), set()
        out = classify(t, prev_ai, owner)
        if is_assistant(t):
            prev_ai = shingles(t.get("text") or "")
        yield out


@work_guard
def main(argv=None):
    ap = argparse.ArgumentParser(prog="meatbag select")
    ap.add_argument("-i", "--input", help="default: <home>/data/turns.jsonl")
    ap.add_argument("-o", "--out", help="default: <home>/data/selected.jsonl")
    a = ap.parse_args(argv)
    src = Path(a.input) if a.input else root() / "data/turns.jsonl"
    out = Path(a.out) if a.out else root() / "data/selected.jsonl"
    if not src.is_file():
        sys.exit(f"meatbag select: no {src} (run meatbag normalize first)")
    kinds: Counter = Counter()
    words: Counter = Counter()
    with src.open() as f, out.open("w") as g:
        from meatbag import people
        from meatbag.voices import decisions
        for t in select((json.loads(l) for l in f if l.strip()), decided=decisions(), graph=people.load()):
            g.write(json.dumps(t) + "\n")
            if t.get("kind"):
                kinds[t["kind"]] += 1
                words["kept"] += len(_words(t["meta"].get("typed", "")))
                words["all"] += len(_words(t.get("text") or ""))
    share = words["kept"] / words["all"] if words["all"] else 0
    print(f"your turns: {dict(kinds)}; {words['kept']} of {words['all']} words kept as typed "
          f"({share:.0%}) -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
