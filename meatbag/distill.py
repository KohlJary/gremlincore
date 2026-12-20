"""meatbag distill: extract, merge, pack (docs/distill.md, section 4; build order step 5).

Reads your own typed words (data/redacted.jsonl, else data/selected.jsonl), with the
held-out conversations removed before anything else happens, and writes first drafts:
receipts, not prose. Every arrow is resumable, and nothing here writes into persona/
unless you say --into-persona.

  shard    by time, about SHARD_WORDS of your words each, so one reader keeps one era
  extract  one reader per shard: lines quoted verbatim, each with a kind and what it
           carries, at most CAP a shard ("a line earns a slot only if a paraphrase would
           lose something"). Saved per shard; a finished shard isn't read again.
  locate   every quote found again in your turns (meatbag/locate.py): the reader's
           pointers are never used, and a quote that can't be found is dropped
  merge    duplicates across shards folded, the shortest saying kept; a line said in
           two or more shards is core, in one shard history; a line from an era you
           flagged (gremlin.toml [[corpus.eras]] flagged = true) is never core
  pack     data/distill/drafts/<FILE>.md, one per kind: - "line" (what it carries)
           (date), under "## Distilled from the corpus", marked first draft

  meatbag distill [--reader local|none] [--no-eval] [--into-persona] [--into-ledger] [--shards N]

The reader is your local model (gremlin.toml [models] local, through Ollama) by
default; --reader none stops after sharding, so you can see what would be read. Its
prompt was written from docs/distill.md for this tool; the first persona's own packing
protocol isn't public.

Holdout first: without eval/holdout_convs.json (meatbag holdout) distill refuses,
because it's the step most tempted to peek. --no-eval says you're not running the
eval, and nothing is held out.

Corrections (kind correction) are packed too, and seed the said ledger: each one found
again becomes a candidate in the distill folder's ledger/said.jsonl. The subject's short
"that's it" right after an AI turn seeds ledger/landed.jsonl the same way (meatbag/seed.py).
--into-ledger appends the candidates to the home's ledger/, with the rule each one sets
left for you to write.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from gremlincore.home import config, root
from meatbag import paths, seed, work_guard
from meatbag.adapters import is_self
from meatbag.locate import Index, locate_all

SHARD_WORDS = 45_000
CAP = 70
KINDS = {"conviction": "CONVICTIONS.md", "move": "MOVES.md", "bit": "LINES.md", "hurt": "HURT.md",
         "taste": "IDOLS.md", "register": "LINES.md", "correction": "CORRECTIONS.md"}
MARKER = "## Distilled from the corpus"
SAME = 0.6          # shingle overlap at which two lines are the same line

READER = """You read one stretch of one person's own typed words, oldest first. Find the lines
that carry who they are, and quote them exactly.

Kinds:
- conviction: something they believe and would argue for
- move: how they push back, decide or get unstuck, in their own words
- bit: a running joke or a turn of phrase that's theirs
- hurt: something that hurt them, said plainly (only what they said, never a diagnosis)
- taste: music, films, books, people they love or can't stand
- register: how they talk when the stakes change (at 2 a.m., when angry, when kind)
- correction: them correcting an AI, word for word

Rules:
- Copy the words exactly as typed: no fixes, no paraphrase, no joining two lines.
- A line earns a slot only if a paraphrase would lose something.
- At most {cap} lines. Fewer is fine.
- Skip anything that reads like someone else's words: pasted text, quoted text, an AI's
  draft they sent back.

Answer with JSON only: {{"lines": [{{"quote": "...", "kind": "...", "carries": "what it carries, in under 15 words"}}]}}"""

Reader = Callable[[str, int], List[Dict]]


def _words(s: str) -> int:
    return len(re.findall(r"\S+", s or ""))


def era_of(ts: Optional[str], eras: List[Dict], last: str) -> str:
    for e in eras:
        if ts and str(ts) < str(e.get("before", "")):
            return e["name"]
    return last


def load_own(src: Path, held: set) -> List[Dict]:
    out = []
    for line in src.open():
        if not line.strip():
            continue
        t = json.loads(line)
        if not is_self(t) or t.get("conv_id") in held:
            continue
        if t.get("kind") not in (None, "typed"):
            continue
        text = (t.get("meta") or {}).get("typed") if "typed" in (t.get("meta") or {}) else t.get("text")
        if text and text.strip():
            out.append(dict(t, _text=text))
    return sorted(out, key=lambda t: (str(t.get("ts") or ""), str(t.get("conv_id")), t.get("idx") or 0))


def shard(turns: List[Dict], size: int = SHARD_WORDS) -> List[List[Dict]]:
    shards, cur, n = [], [], 0
    for t in turns:
        w = _words(t["_text"])
        if cur and n + w > size:
            shards.append(cur)
            cur, n = [], 0
        cur.append(t)
        n += w
    if cur:
        shards.append(cur)
    return shards


def shard_text(ts: List[Dict]) -> str:
    return "\n\n".join(f"[{str(t.get('ts') or '')[:10]}] {t['_text']}" for t in ts)


def local_reader(model: str, num_ctx: int = 81920) -> Reader:
    from meatbag.local_llm import chat_json

    def read(text: str, cap: int) -> List[Dict]:
        got = chat_json(model, READER.format(cap=cap), text, num_ctx=num_ctx, timeout=1800)
        return list((got or {}).get("lines") or [])
    return read


def extract(shards: List[List[Dict]], reader: Reader, out_dir: Path, cap: int = CAP,
            log=lambda m: None) -> List[Dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    found = []
    for i, ts in enumerate(shards):
        p = out_dir / f"shard-{i:03d}.jsonl"
        if p.exists():
            rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
            log(f"shard {i}: read before ({len(rows)} lines)")
        else:
            rows = []
            for r in reader(shard_text(ts), cap)[:cap]:
                if isinstance(r, dict) and r.get("quote") and r.get("kind") in KINDS:
                    rows.append({"quote": str(r["quote"]).strip(), "kind": r["kind"],
                                 "carries": str(r.get("carries") or "").strip()[:200], "shard": i})
            p.write_text("".join(json.dumps(r) + "\n" for r in rows))
            log(f"shard {i}: {len(rows)} lines")
        found += rows
    return found


def _sh(s: str) -> set:
    w = re.findall(r"[\w']+", s.lower())
    return {" ".join(w[i:i + 3]) for i in range(len(w) - 2)} or {" ".join(w)}


def merge(entries: List[Dict], eras: Dict[str, bool]) -> List[Dict]:
    """Same kind and the same line (SAME overlap) fold into one, the shortest saying kept.
    Core: said in two or more shards, and not only in flagged eras."""
    groups: List[List[Dict]] = []
    for e in sorted(entries, key=lambda e: len(e["quote"])):
        s = _sh(e["quote"])
        for g in groups:
            if g[0]["kind"] == e["kind"]:
                s0 = _sh(g[0]["quote"])
                if len(s & s0) / max(1, min(len(s), len(s0))) >= SAME:
                    g.append(e)
                    break
        else:
            groups.append([e])
    out = []
    for g in groups:
        best = dict(g[0])
        shards = {e["shard"] for e in g}
        clean_eras = {e.get("era") for e in g if not eras.get(e.get("era"), False)}
        best["shards"] = sorted(shards)
        best["standing"] = "core" if len(shards) >= 2 and clean_eras else "history"
        if not clean_eras:
            best["flagged_era"] = True
        out.append(best)
    return sorted(out, key=lambda e: (e["kind"], e["standing"] != "core", str(e.get("ts") or "")))


def pack(entries: List[Dict]) -> Dict[str, str]:
    """{file name: markdown}: receipts, one line each, core first."""
    files: Dict[str, List[str]] = defaultdict(list)
    for e in entries:
        date = str(e.get("ts") or "")[:10]
        carries = f" ({e['carries']})" if e.get("carries") else ""
        tag = " *[history]*" if e["standing"] == "history" else ""
        files[KINDS[e["kind"]]].append(f'- "{e["quote"]}"{carries}{tag} ({date})' if date else
                                       f'- "{e["quote"]}"{carries}{tag}')
    return {name: f"{MARKER}\n\n*First draft, from meatbag distill: every line is yours, found again in your "
                  f"turns. Read it cold and edit it; your edits make it yours.*\n\n" + "\n".join(lines) + "\n"
            for name, lines in files.items()}


def into_persona(persona: Path, name: str, section: str) -> Path:
    """Replace (or add) the file's distilled section; everything above the marker stays."""
    p = persona / name
    head = p.read_text().split(MARKER, 1)[0].rstrip() + "\n\n" if p.exists() else f"# {Path(name).stem.title()}\n\n"
    p.write_text(head + section)
    return p


def run(src: Path, held: set, reader: Optional[Reader], work: Path, cfg: Dict, cap: int = CAP,
        size: int = SHARD_WORDS, max_shards: Optional[int] = None, log=lambda m: None) -> Dict:
    eras_cfg = cfg["corpus"].get("eras") or []
    last = cfg["corpus"].get("last_era", "all")
    flagged = {e["name"]: bool(e.get("flagged")) for e in eras_cfg}
    own = load_own(src, held)
    shards = shard(own, size)
    if max_shards is not None:
        shards = shards[:max_shards]
    log(f"{len(own)} of your turns, {sum(_words(t['_text']) for t in own)} words, {len(shards)} shards")
    if reader is None:
        return {"turns": len(own), "shards": len(shards), "read": False}
    raw = extract(shards, reader, work / "extract", cap, log)
    kept, dropped = locate_all(raw, Index(own))
    for e in kept:
        e["era"] = era_of(e.get("ts"), eras_cfg, last)
    merged = merge(kept, flagged)
    drafts = pack(merged)
    d = work / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    for name, text in drafts.items():
        (d / name).write_text(text)
    (work / "dropped.jsonl").write_text("".join(json.dumps(e) + "\n" for e in dropped))
    said = seed.said(merged)
    landed = seed.landed(seed.read_turns(src), held)
    seed.write(said, work / "ledger" / "said.jsonl")
    seed.write(landed, work / "ledger" / "landed.jsonl")
    return {"turns": len(own), "shards": len(shards), "read": True, "lines": len(raw), "located": len(kept),
            "dropped": len(dropped), "entries": len(merged),
            "core": sum(e["standing"] == "core" for e in merged), "files": sorted(drafts),
            "said": len(said), "landed": len(landed)}


@work_guard
def main(argv=None):
    ap = argparse.ArgumentParser(prog="meatbag distill")
    ap.add_argument("--reader", choices=["local", "none"], default="local")
    ap.add_argument("--no-eval", action="store_true", help="you're not running the eval: hold nothing out")
    ap.add_argument("--into-persona", action="store_true", help="write the drafts into persona/*.md")
    ap.add_argument("--into-ledger", action="store_true",
                    help="append the said and landed candidates to ledger/ (the rule each sets is yours to write)")
    ap.add_argument("--shards", type=int, help="read only the first N shards (a trial run)")
    a = ap.parse_args(argv)
    cfg = config()
    src = next((p for p in (paths.data("redacted.jsonl"), paths.data("selected.jsonl")) if p.is_file()), None)
    if src is None:
        sys.exit("meatbag distill: no data/selected.jsonl (run meatbag select, then meatbag redact)")
    hp = paths.evaldir("holdout_convs.json")
    if hp.exists():
        held = set(json.loads(hp.read_text())["conv_ids"])
    elif a.no_eval:
        held = set()
    else:
        sys.exit("meatbag distill: run meatbag holdout first, so the eval's conversations leave before "
                 "any reader sees anything. Not running the eval? --no-eval.")
    if src.name == "selected.jsonl":
        print("meatbag distill: reading selected.jsonl; run meatbag redact first to take other people's "
              "details out before a reader sees them.", file=sys.stderr)
    reader = local_reader(cfg["models"]["local"]) if a.reader == "local" else None
    res = run(src, held, reader, paths.data("distill"), cfg, max_shards=a.shards,
              log=lambda m: print(m, file=sys.stderr))
    if res.get("read") and a.into_persona:
        for name in res["files"]:
            into_persona(root() / "persona", name, (paths.data("distill/drafts") / name).read_text())
        print("written into persona/ under the marker; run meatbag quotecheck on each, then edit.", file=sys.stderr)
    if res.get("read") and a.into_ledger:
        for name in ("said", "landed"):
            n = seed.into_ledger(seed.read_jsonl(paths.data("distill/ledger", f"{name}.jsonl")),
                                 root() / "ledger" / f"{name}.jsonl")
            print(f"ledger/{name}.jsonl: {n} new candidate(s); write the rule each one sets.", file=sys.stderr)
    print(json.dumps(res), file=sys.stderr)


if __name__ == "__main__":
    main()
