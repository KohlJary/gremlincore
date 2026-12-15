"""Read exports into one turn schema (v2: meatbag/adapters.py, docs/distill.md section 1).

Each line of the output is one turn:
  {schema, source, conv_id, title, idx, ts, speaker, role, audience, kind, text, meta}
role is self, other or assistant. Each format has an adapter; the first that recognises
a file reads it (docs/export-formats.md). Today: Claude and ChatGPT exports (the zip or
the conversations.json inside it), Claude Code session logs (a .jsonl or a folder of
them) and RSS/Atom feeds.

  meatbag normalize path/to/export.zip [more.zip ...]   -> data/turns.jsonl
"""
import argparse
import json
import sys
from pathlib import Path

from gremlincore.home import root
from meatbag import work_guard
from meatbag.adapters import claude_turns, detect, gpt_turns  # noqa: F401  (claude_turns, gpt_turns: kept for callers)


def turns(path):
    return detect(path).turns(Path(path).expanduser())


@work_guard
def main(argv=None):
    ap = argparse.ArgumentParser(prog="meatbag normalize")
    ap.add_argument("exports", nargs="+")
    ap.add_argument("-o", "--out", help="default: <home>/data/turns.jsonl")
    a = ap.parse_args(argv)
    out = Path(a.out) if a.out else root() / "data/turns.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out.open("w") as f:
        for p in a.exports:
            for t in turns(p):
                f.write(json.dumps(t) + "\n")
                n += 1
    print(f"{n} turns -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
