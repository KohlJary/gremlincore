"""meatbag: your AI-chat exports in, a persona corpus out.

Run from the agent's home (or set GREMLIN_HOME). Every command refuses to
run in a work home (work = true in gremlin.toml), and exits 4. In pipeline order:

  meatbag normalize EXPORT ...        Claude / ChatGPT exports, Claude Code logs, RSS/Atom -> data/turns.jsonl
  meatbag voices [decide REF WHO|list] turns on your account someone else typed: proposed, you decide
  meatbag people [decide REF yes|no|merge A B|type ID T|list]  who's who across platforms: proposed, you merge
  meatbag select                      only what you typed: pastes, quotes, echoes marked -> data/selected.jsonl
  meatbag redact                      emails, phone numbers, @handles, listed names out -> data/redacted.jsonl
  meatbag mine tag                    one domain label per conversation (local model)
  meatbag mine moves                  overrides, convictions, gremlin flags (local model)
  meatbag sort                        sort gremlin flags: gremlin / out_there / funny / hurt
  meatbag holdout                     hold out whole conversations for the eval
  meatbag open-corpus                 corpus/ without them; full files leave the home
  meatbag hunt                        high-recall gremlin pass over corpus/ (coarse)
  meatbag snapshot                    data/distill/: what the distiller may read
  meatbag distill [--no-eval]         extract, locate, merge, pack: first drafts in data/distill/drafts/
  meatbag select-cases                NOT BUILT: prints the manual steps, exits 3
  meatbag quotecheck FILE [--mark]    are the persona's quotes really yours?
  meatbag voice [--days N]            your other writing (default: reads nothing)
  meatbag arms [--renormalize]        run the pre-registered eval arms (claude -p)
  meatbag report                      data/morning-report.md
"""
import importlib
import sys

COMMANDS = {
    "normalize": "normalize", "select": "select_typed", "redact": "redact", "voices": "voices", "people": "people", "distill": "distill", "mine": "mine", "sort": "sort_gremlin", "hunt": "gremlin_hunt",
    "holdout": "holdout", "open-corpus": "open_corpus", "snapshot": "distill_snapshot",
    "quotecheck": "quotecheck", "voice": "voice", "arms": "arms", "report": "morning_report",
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    cmd, rest = argv[0], argv[1:]
    from . import refuse_work_home, stubs
    refuse_work_home()
    if cmd == "select-cases":
        return stubs.select_cases(rest)
    if cmd not in COMMANDS:
        print(f"unknown command {cmd!r}\n" + __doc__, file=sys.stderr)
        return 2
    mod = importlib.import_module(f"meatbag.{COMMANDS[cmd]}")
    return mod.main(rest) or 0


if __name__ == "__main__":
    sys.exit(main())
