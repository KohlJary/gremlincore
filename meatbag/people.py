"""People: a local graph of who's in your corpora (docs/distill.md, "Voices across corpora:
a people graph").

One person has a Discord handle, a Bluesky handle and a sent-mail address; one account can
carry two voices. The graph ties them together so that every turn of theirs, wherever it
came from, points at one entity. It lives in data/people/ and never leaves the home:
turns that travel carry only a hash of the entity's local id, and nothing from the graph
enters persona/.

  meatbag people                      read data/turns.jsonl and your voice decisions; new
                                      handles become candidates, possible merges are queued
  meatbag people list                 entities, their handles, and the merge queue
  meatbag people decide REF yes|no    a proposed merge: you decide; no is remembered
  meatbag people merge A B            merge two entities you know are one (ids from list)
  meatbag people type ID TYPE         person (the default), org or daemon

The schema is PeopleDex's: entities (person, org, daemon), attributes keyed by platform
with their source and confidence, typed relationships, and merge.

  - Accounts resolve by handle. A (platform, handle) seen before maps to its entity; a new
    one is a candidate. Merges across handles are only ever proposed, by plain matching
    (the same name once case, a leading @, a #1234 tag, an email's domain and punctuation
    are set aside). No model is asked, and nothing is merged until you say so.
  - Each voice you confirmed on your own account (meatbag voices decide) is its own
    entity, related to you by "voice_on_account".
  - Don't import an agent's own people memory into this. What an agent has noticed about
    the people it knows is its memory, not a data source.

select and redact read the graph when it exists: a turn whose speaker resolves becomes
"e:" plus a hash of the entity's id, the same for every handle of a merged entity. A
speaker the graph doesn't know is hashed by platform and handle, as before.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from gremlincore.home import config, root
from meatbag import work_guard

SELF = "self"
TYPES = ("person", "org", "daemon")
VOICE = "voice"          # the platform key for a voice confirmed on the subject's own account
MIN_KEY = 3              # match keys shorter than this ("al", "j") propose nothing


def _dir() -> Path:
    return root() / "data/people"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def empty(owner: str = "") -> Dict:
    return {"entities": {SELF: {"type": "person", "name": owner or SELF, "created": _now()}},
            "attributes": [], "relationships": [], "merged": {}, "declined": []}


def load(path: Optional[Path] = None) -> Optional[Dict]:
    p = path or _dir() / "graph.json"
    return json.loads(p.read_text()) if p.is_file() else None


def save(g: Dict, path: Optional[Path] = None) -> Path:
    p = path or _dir() / "graph.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(g, indent=1, sort_keys=True))
    tmp.replace(p)
    return p


# -- resolving ---------------------------------------------------------------------------

def live(g: Dict, eid: str) -> str:
    """An entity's id after every merge it went through."""
    seen = set()
    while eid in g["merged"] and eid not in seen:
        seen.add(eid)
        eid = g["merged"][eid]
    return eid


def resolve(g: Optional[Dict], platform: str, handle: str) -> Optional[str]:
    """The entity a (platform, handle) belongs to, or None if the graph hasn't seen it."""
    if not g or not handle:
        return None
    for a in g["attributes"]:
        if a["type"] == "handle" and a["key"] == platform and a["value"] == handle:
            return live(g, a["entity"])
    return None


def entity_hash(eid: str) -> str:
    """What a turn carries instead of a name: a hash of a local, random id. It can't be
    reversed by guessing handles, and every handle of one entity gets the same one."""
    return "e:" + hashlib.sha256(eid.encode()).hexdigest()[:16]


def speaker_for(g: Optional[Dict], platform: str, handle: str) -> Optional[str]:
    eid = resolve(g, platform, handle)
    return entity_hash(eid) if eid else None


# -- building ----------------------------------------------------------------------------

def add_handle(g: Dict, platform: str, handle: str, source: str, name: Optional[str] = None) -> Tuple[str, bool]:
    """(entity id, created?) for a handle; a new handle is a new candidate entity."""
    eid = resolve(g, platform, handle)
    if eid:
        return eid, False
    eid = uuid.uuid4().hex[:12]
    g["entities"][eid] = {"type": "person", "name": name or handle, "created": _now()}
    g["attributes"].append({"entity": eid, "type": "handle", "key": platform, "value": handle,
                            "source": source, "confidence": 1.0, "created": _now()})
    return eid, True


def relate(g: Dict, a: str, b: str, kind: str, source: str) -> None:
    if not any(r["a"] == a and r["b"] == b and r["type"] == kind for r in g["relationships"]):
        g["relationships"].append({"a": a, "b": b, "type": kind, "source": source, "created": _now()})


def ingest(g: Dict, turns: Iterable[Dict], voices: Dict[str, str]) -> Dict[str, int]:
    """Every other speaker in the turns, and every voice you confirmed, into the graph."""
    n = {"handles": 0, "voices": 0}
    for t in turns:
        who = str(t.get("speaker") or "")
        if t.get("role") != "other" or not who or who.startswith(("h:", "e:")):
            continue        # a hashed speaker is already anonymous: nothing to resolve
        _, new = add_handle(g, t.get("source") or "", who, source=f"turn {t.get('conv_id')}:{t.get('idx')}")
        n["handles"] += new
    for ref, who in sorted(voices.items()):
        if who == SELF:
            continue
        eid, new = add_handle(g, VOICE, who, source=f"voices decide {ref}", name=who)
        relate(g, eid, SELF, "voice_on_account", source=f"voices decide {ref}")
        n["voices"] += new
    return n


# -- proposing merges --------------------------------------------------------------------

TAG = re.compile(r"#\d{4}$")


def match_keys(value: str) -> List[str]:
    v = (value or "").strip().lower().lstrip("@")
    v = TAG.sub("", v)
    if "@" in v:
        v = v.split("@", 1)[0]                       # an email's local part
    k = re.sub(r"[^a-z0-9]", "", v)
    return [k] if len(k) >= MIN_KEY else []


def _keys(g: Dict, eid: str) -> Dict[str, str]:
    """match key -> what it came from, for an entity and everything merged into it."""
    out: Dict[str, str] = {}
    members = {e for e in g["entities"] if live(g, e) == eid}
    for a in g["attributes"]:
        if a["entity"] in members and a["type"] in ("handle", "name"):
            for k in match_keys(a["value"]):
                out.setdefault(k, f"{a['key'] or a['type']}:{a['value']}")
    for e in members:
        for k in match_keys(g["entities"][e]["name"]):
            out.setdefault(k, f"name:{g['entities'][e]['name']}")
    return out


def pair_ref(a: str, b: str) -> str:
    """A proposal's ref, from the pair itself, so it stays the same while others are decided."""
    return "m" + hashlib.sha256("\0".join(sorted((a, b))).encode()).hexdigest()[:6]


def declined(g: Dict, a: str, b: str) -> bool:
    return sorted((a, b)) in [sorted(p) for p in g["declined"]]


def propose(g: Dict) -> List[Dict]:
    """Pairs of live entities that might be one, for you to decide. Never yourself: your own
    accounts are role self in their exports already."""
    ids = sorted(e for e in g["entities"] if live(g, e) == e and e != SELF)
    keys = {e: _keys(g, e) for e in ids}
    out = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            shared = sorted(set(keys[a]) & set(keys[b]))
            if shared and not declined(g, a, b):
                k = shared[0]
                out.append({"ref": pair_ref(a, b), "a": a, "b": b,
                            "why": f"{keys[a][k]} ~ {keys[b][k]}"})
    return out


def merge(g: Dict, a: str, b: str, source: str) -> str:
    """b goes into a. Its handles and relationships stay recorded under b and resolve to a."""
    a, b = live(g, a), live(g, b)
    if a == b:
        return a
    if b == SELF:
        a, b = b, a
    g["merged"][b] = a
    g.setdefault("merges", []).append({"into": a, "from": b, "source": source, "at": _now()})
    return a


def _label(g: Dict, eid: str) -> str:
    hs = [f"{x['key']}:{x['value']}" for x in g["attributes"]
          if x["type"] == "handle" and live(g, x["entity"]) == eid]
    e = g["entities"][eid]
    return f"{eid}  {e['name']} ({e['type']})  " + ", ".join(hs)


# -- cli ---------------------------------------------------------------------------------

def _queue() -> Dict[str, Dict]:
    p = _dir() / "queue.jsonl"
    return {e["ref"]: e for e in map(json.loads, p.read_text().splitlines())} if p.is_file() else {}


def _write_queue(q: List[Dict]) -> None:
    (_dir() / "queue.jsonl").write_text("".join(json.dumps(e) + "\n" for e in q))


def _known(g: Dict, eid: str) -> str:
    if eid not in g["entities"]:
        sys.exit(f"meatbag people: no entity {eid!r} (meatbag people list)")
    return live(g, eid)


@work_guard
def main(argv=None):
    ap = argparse.ArgumentParser(prog="meatbag people")
    sub = ap.add_subparsers(dest="cmd")
    d = sub.add_parser("decide")
    d.add_argument("ref")
    d.add_argument("answer", choices=("yes", "no"))
    m = sub.add_parser("merge")
    m.add_argument("a")
    m.add_argument("b")
    ty = sub.add_parser("type")
    ty.add_argument("id")
    ty.add_argument("type", choices=TYPES)
    sub.add_parser("list")
    ap.add_argument("-i", "--input", help="default: <home>/data/turns.jsonl")
    a = ap.parse_args(argv)
    _dir().mkdir(parents=True, exist_ok=True)
    g = load() or empty(config()["owner"]["name"])

    if a.cmd == "list":
        for eid in sorted(e for e in g["entities"] if live(g, e) == e):
            print(_label(g, eid))
        for e in _queue().values():
            print(f"\n{e['ref']}  merge?  {e['why']}\n    {_label(g, live(g, e['a']))}\n    {_label(g, live(g, e['b']))}")
        return
    if a.cmd == "type":
        g["entities"][_known(g, a.id)]["type"] = a.type
        save(g)
        print(f"{a.id}: {a.type}", file=sys.stderr)
        return
    if a.cmd in ("decide", "merge"):
        if a.cmd == "decide":
            q = _queue()
            if a.ref not in q:
                sys.exit(f"meatbag people: {a.ref} isn't in the queue (meatbag people list)")
            x, y, src = q[a.ref]["a"], q[a.ref]["b"], f"people decide {a.ref}"
        else:
            x, y, src, a.answer = _known(g, a.a), _known(g, a.b), "people merge", "yes"
        if a.answer == "yes":
            into = merge(g, x, y, src)
            print(f"merged -> {_label(g, into)}", file=sys.stderr)
        else:
            g["declined"].append(sorted((live(g, x), live(g, y))))
            print("not merged; it won't be proposed again", file=sys.stderr)
        save(g)
        _write_queue(propose(g))
        return

    from meatbag.voices import decisions
    src = Path(a.input) if a.input else root() / "data/turns.jsonl"
    if not src.is_file():
        sys.exit(f"meatbag people: no {src} (run meatbag normalize first)")
    with src.open() as f:
        n = ingest(g, (json.loads(l) for l in f if l.strip()), decisions())
    save(g)
    q = propose(g)
    _write_queue(q)
    live_n = sum(1 for e in g["entities"] if live(g, e) == e)
    print(f"{n['handles']} new handles, {n['voices']} new voices; {live_n} entities; "
          f"{len(q)} possible merges for you to decide -> {_dir()}\n"
          "Decide each: meatbag people decide REF yes|no. Nothing is merged until you do.", file=sys.stderr)


if __name__ == "__main__":
    main()
