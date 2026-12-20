"""Mechanical redaction: other people's contact details and names out, before any reader
sees the corpus (docs/distill.md, sections 2 and 7 of the build order).

A reader in the hand run found a stranger's email address in a corpus that was supposed
to be clean. So this doesn't rely on a reader noticing: every turn's text (and its
meta.typed) goes through fixed patterns, and what they match is replaced with a
placeholder that says what was there.

  - emails -> [email]
  - phone numbers (7 to 15 digits with the usual separators, or 10 to 15 in a row; not
    dates or year ranges) -> [phone]
  - @handles (not an email's @) -> [@handle]
  - names listed in gremlin.toml [filters] redact_names, whole words, any case -> [person]
  - other people's speaker names: a turn whose role is "other" keeps only a hash, never a
    name: its entity's (meatbag people) when the graph knows the speaker, else
    adapters.speaker_id of platform and handle

The subject's own details are redacted too: a persona doesn't need its owner's phone
number, and a pattern can't tell whose number it is. Counts of what was redacted go in
meta.redacted, never the redacted text.

  meatbag redact [-i data/selected.jsonl] [-o data/redacted.jsonl]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

from gremlincore.home import config, root
from meatbag import people, work_guard
from meatbag.adapters import speaker_id
from meatbag.people import speaker_for

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<![\w/.-])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?)?\d{2,4}(?:[\s.-]\d{2,4}){1,4}(?![\w/-])")
HANDLE = re.compile(r"(?<![\w@.])@[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,38}[A-Za-z0-9_])?")
DATEISH = re.compile(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}$|^\d{1,2}[-./]\d{1,2}[-./]\d{2,4}$"
                     r"|^(?:19|20)\d{2}\s?[-.]\s?(?:19|20)\d{2}$")      # dates and year ranges
BARE = re.compile(r"(?<![\w.-])\+?\d{10,15}(?![\w.-])")                      # 5551234567


def _phone(m: re.Match) -> str:
    s = m.group(0)
    digits = sum(ch.isdigit() for ch in s)
    if digits < 7 or digits > 15 or DATEISH.match(s.strip()):
        return s            # a year range, a date, a version number: not a phone
    return "[phone]"


def names_pattern(names: Iterable[str]) -> Optional[re.Pattern]:
    names = sorted({n.strip() for n in names if n and n.strip()}, key=len, reverse=True)
    if not names:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(n) for n in names) + r")\b", re.I)


def redact_text(text: str, names: Optional[re.Pattern] = None) -> Tuple[str, Counter]:
    c: Counter = Counter()

    def sub(pat, repl, s, label):
        def f(m):
            out = repl(m) if callable(repl) else repl
            if out != m.group(0):
                c[label] += 1
            return out
        return pat.sub(f, s)

    text = sub(EMAIL, "[email]", text, "email")
    text = sub(PHONE, _phone, text, "phone")
    text = sub(BARE, "[phone]", text, "phone")
    text = sub(HANDLE, "[@handle]", text, "handle")
    if names is not None:
        text = sub(names, "[person]", text, "name")
    return text, c


def redact_turn(t: Dict, names: Optional[re.Pattern] = None, graph: Optional[Dict] = None) -> Dict:
    t = dict(t, meta=dict(t.get("meta") or {}))
    total: Counter = Counter()
    text, c = redact_text(t.get("text") or "", names)
    t["text"] = text
    total += c
    if t["meta"].get("typed"):
        t["meta"]["typed"], _ = redact_text(t["meta"]["typed"], names)
    if t.get("role") == "other" and not str(t.get("speaker") or "").startswith(("h:", "e:")):
        platform, handle = t.get("source") or "", str(t.get("speaker") or "")
        t["speaker"] = speaker_for(graph, platform, handle) or speaker_id(platform, handle)
        total["speaker"] += 1
    if t.get("title"):
        t["title"], c2 = redact_text(t["title"], names)
        total += c2
    if total:
        t["meta"]["redacted"] = dict(total)
    return t


def redact(turns: Iterable[Dict], names: Iterable[str] = (), graph: Optional[Dict] = None) -> Iterator[Dict]:
    pat = names_pattern(names)
    for t in turns:
        yield redact_turn(t, pat, graph)


@work_guard
def main(argv=None):
    ap = argparse.ArgumentParser(prog="meatbag redact")
    ap.add_argument("-i", "--input", help="default: <home>/data/selected.jsonl")
    ap.add_argument("-o", "--out", help="default: <home>/data/redacted.jsonl")
    a = ap.parse_args(argv)
    src = Path(a.input) if a.input else root() / "data/selected.jsonl"
    out = Path(a.out) if a.out else root() / "data/redacted.jsonl"
    if not src.is_file():
        sys.exit(f"meatbag redact: no {src} (run meatbag select first)")
    names: List[str] = list(config()["filters"].get("redact_names") or [])
    total: Counter = Counter()
    n = 0
    with src.open() as f, out.open("w") as g:
        for t in redact((json.loads(l) for l in f if l.strip()), names, people.load()):
            g.write(json.dumps(t) + "\n")
            total.update((t.get("meta") or {}).get("redacted") or {})
            n += 1
    print(f"{n} turns; redacted {dict(total) or 'nothing'} -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
