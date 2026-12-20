"""Voices: turns on your account that someone else typed (docs/distill.md, "Voices across
corpora" and select's lesson 2).

One account can carry more than one voice: a shared login, a partner or a kid on the same
ChatGPT. A voice that isn't yours must never go into your mouth. The model only proposes;
you decide.

  meatbag voices                 find voices; write the queue (data/voices/queue.jsonl)
  meatbag voices decide REF WHO  REF is conv_id:idx from the queue; WHO is a voice's name,
                                 or "self" (it's you)
  meatbag voices list            the queue, with what's been decided

How it finds them:
  - Declarations are labeled examples: a turn that opens "Sam here", "it's Sam typing",
    "this is Sam" (a name other than yours). Each declared name is a voice.
  - Each voice, and you, get a fingerprint: rates of function words, pronouns and
    punctuation, and turn length. Stylometry on short chat turns is weak, so the
    fingerprint only sorts the queue: every unlabeled turn of yours (MIN_WORDS or more)
    that sits nearer another voice than you, by MARGIN, is proposed for you to decide.
  - Declared turns are proposed too, so you confirm them as well: "Sam here" could be
    you quoting Sam.

select reads data/voices/decisions.jsonl: a turn you said is another voice's becomes
role "other", its speaker a hash (adapters.speaker_id), its kind empty. Nothing is
decided for you.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from gremlincore.home import config, root
from meatbag import work_guard
from meatbag.adapters import is_self, speaker_id

MIN_WORDS = 12
MARGIN = 0.05
DECLARE = re.compile(r"^\W*(?:(?:hi|hey|hello)[,!.]?\s+)?(?:it'?s|this is|i'?m)\s+([A-Z][a-z]{1,20})\b"
                     r"(?:\s+(?:here|typing|writing|speaking|on (?:here|this)|now))?"
                     r"|^\W*([A-Z][a-z]{1,20})\s+here\b", re.M)
FUNCTION = ("the a an and but or so because if then i me my mine we us our you your he him his she her they "
            "them their it its this that these those is am are was were be been being have has had do does did "
            "not no just really very like actually literally gonna wanna lol omg ok okay yeah yes").split()
PUNCT = ("!", "?", "...", ",", ";", ":", "-", "(", "'", '"', ".")
WORD = re.compile(r"[a-z']+")


def ref(t: Dict) -> str:
    return f"{t.get('conv_id')}:{t.get('idx')}"


NOT_NAMES = set("""sorry sure fine done back going still just also not so here there gonna trying
working tired ready okay good great home out busy new late early that this what me you""".split())


def declared(text: str, owner: str) -> Optional[str]:
    m = DECLARE.search((text or "")[:200])
    if not m:
        return None
    name = m.group(1) or m.group(2)
    return None if name.lower() == owner.lower() or name.lower() in NOT_NAMES else name


def features(text: str) -> Dict[str, float]:
    low = (text or "").lower()
    words = WORD.findall(low)
    n = max(1, len(words))
    c = Counter(words)
    f = {f"w:{w}": c[w] / n for w in FUNCTION}
    for p in PUNCT:
        f[f"p:{p}"] = low.count(p) / n
    f["len"] = min(1.0, len(words) / 200)
    f["caps"] = sum(ch.isupper() for ch in text or "") / max(1, len(text or ""))
    return f


def _mean(vs: List[Dict[str, float]]) -> Dict[str, float]:
    keys = vs[0].keys()
    return {k: sum(v[k] for v in vs) / len(vs) for k in keys}


def _cos(a: Dict[str, float], b: Dict[str, float]) -> float:
    dot = sum(a[k] * b.get(k, 0.0) for k in a)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def scan(turns: Iterable[Dict], owner: str) -> List[Dict]:
    """The queue: declared turns, and unlabeled ones nearer another voice than yours."""
    mine = [t for t in turns if is_self(t)]
    labeled: Dict[str, List[Dict]] = defaultdict(list)
    plain: List[Dict] = []
    for t in mine:
        who = declared(t.get("text") or "", owner)
        (labeled[who] if who else plain).append(t)
    queue = [{"ref": ref(t), "proposed": who, "why": "declared", "score": None,
              "text": (t.get("text") or "")[:300]} for who, ts in labeled.items() for t in ts]
    if not labeled:
        return queue
    long_plain = [t for t in plain if len(WORD.findall((t.get("text") or "").lower())) >= MIN_WORDS]
    if not long_plain:
        return queue
    centroids = {who: _mean([features(t["text"]) for t in ts]) for who, ts in labeled.items()}
    centroids[owner] = _mean([features(t["text"]) for t in long_plain])
    for t in long_plain:
        f = features(t["text"])
        sims = {who: _cos(f, c) for who, c in centroids.items()}
        best = max(sims, key=sims.get)
        if best != owner and sims[best] - sims[owner] >= MARGIN:
            queue.append({"ref": ref(t), "proposed": best, "why": "fingerprint",
                          "score": round(sims[best] - sims[owner], 3), "text": t["text"][:300]})
    return queue


def _dir() -> Path:
    return root() / "data/voices"


def decisions(path: Optional[Path] = None) -> Dict[str, str]:
    """ref -> who, the latest decision for each turn."""
    p = path or _dir() / "decisions.jsonl"
    out: Dict[str, str] = {}
    if p.is_file():
        for line in p.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                out[d["ref"]] = d["who"]
    return out


def apply(t: Dict, decided: Dict[str, str], graph: Optional[Dict] = None) -> Dict:
    """A turn you said is another voice's leaves your mouth: role other, its speaker hashed
    (the voice's entity, once meatbag people has it in the graph)."""
    who = decided.get(ref(t))
    if not who or who == "self" or not is_self(t):
        return t
    from meatbag.people import VOICE, speaker_for
    t = dict(t, meta=dict(t.get("meta") or {}))
    t["role"], t["kind"] = "other", None
    t["speaker"] = speaker_for(graph, VOICE, who) or speaker_id("voice", who)
    t["meta"]["voice"] = "confirmed other"
    t["meta"].pop("typed", None)
    return t


@work_guard
def main(argv=None):
    ap = argparse.ArgumentParser(prog="meatbag voices")
    sub = ap.add_subparsers(dest="cmd")
    d = sub.add_parser("decide")
    d.add_argument("ref")
    d.add_argument("who")
    sub.add_parser("list")
    ap.add_argument("-i", "--input", help="default: <home>/data/turns.jsonl")
    a = ap.parse_args(argv)
    vd = _dir()
    vd.mkdir(parents=True, exist_ok=True)
    if a.cmd == "decide":
        q = {e["ref"]: e for e in map(json.loads, (vd / "queue.jsonl").read_text().splitlines())} \
            if (vd / "queue.jsonl").is_file() else {}
        if a.ref not in q:
            sys.exit(f"meatbag voices: {a.ref} isn't in the queue (meatbag voices list)")
        with (vd / "decisions.jsonl").open("a") as f:
            f.write(json.dumps({"ref": a.ref, "who": a.who}) + "\n")
        print(f"{a.ref}: {a.who}", file=sys.stderr)
        return
    if a.cmd == "list":
        done = decisions()
        for line in (vd / "queue.jsonl").read_text().splitlines() if (vd / "queue.jsonl").is_file() else []:
            e = json.loads(line)
            print(f"{e['ref']}  {e['proposed']} ({e['why']})  -> {done.get(e['ref'], 'undecided')}\n    {e['text'][:160]}")
        return
    src = Path(a.input) if a.input else root() / "data/turns.jsonl"
    if not src.is_file():
        sys.exit(f"meatbag voices: no {src} (run meatbag normalize first)")
    owner = config()["owner"]["name"]
    q = scan((json.loads(l) for l in src.open() if l.strip()), owner)
    (vd / "queue.jsonl").write_text("".join(json.dumps(e) + "\n" for e in q))
    voices = Counter(e["proposed"] for e in q)
    print(f"{len(q)} turns for you to decide, by voice: {dict(voices) or 'none found'} -> {vd / 'queue.jsonl'}\n"
          "Decide each: meatbag voices decide REF NAME (or self). Undecided turns stay yours.", file=sys.stderr)


if __name__ == "__main__":
    main()
