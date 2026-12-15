"""distill with a stand-in reader (invented corpus, Gregiverse): receipts found again, inventions dropped."""
import json

import pytest

from meatbag import cli, distill
from meatbag.adapters import turn

LINES = {
    "2025-01-10": "Brisket is a lifestyle, not a meal. Twelve hours, no peeking, no exceptions.",
    "2025-03-02": "No, that's the corporate version. Say it like you'd say it at the grill.",
    "2025-06-20": "Brisket is a lifestyle, not a meal, twelve hours and no peeking ever.",
    "2025-09-14": "Charcoal. Next question. Gas grills are for people who hate weekends.",
}


def corpus(tmp_path, held_conv=None):
    rows = []
    for i, (ts, text) in enumerate(LINES.items()):
        rows.append(turn("claude", f"c{i}", "", 0, ts, "self", "self", "private", text, kind="typed"))
        rows[-1]["meta"]["typed"] = text
        rows.append(turn("claude", f"c{i}", "", 1, ts, "claude", "assistant", "private", "Got it."))
    rows.append(turn("claude", "c9", "", 0, "2025-10-01", "self", "self", "private", "pasted docs", kind="paste"))
    p = tmp_path / "selected.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return p


def reader(text, cap):
    """Quotes what's in the shard, plus a paraphrase and an invention it should never get away with."""
    out = []
    if "lifestyle" in text:
        out.append({"quote": "Brisket is a lifestyle, not a meal", "kind": "conviction", "carries": "food as identity"})
    if "corporate version" in text:
        out.append({"quote": "that's the corporate version. Say it like you'd say it at the grill", "kind": "correction"})
        out.append({"quote": "Corporate speak is never the answer for anyone", "kind": "move"})   # a paraphrase
    if "Charcoal" in text:
        out.append({"quote": "Gas grills are for people who hate weekends", "kind": "bit"})
        out.append({"quote": "I invented this line myself just now", "kind": "taste"})           # never said
        out.append({"quote": "Charcoal. Next question.", "kind": "not-a-kind"})
    return out


CFG = {"corpus": {"eras": [{"name": "early", "before": "2025-05"}], "last_era": "late"}}


def test_receipts_are_found_again_merged_and_packed(tmp_path):
    res = distill.run(corpus(tmp_path), set(), reader, tmp_path / "work", CFG, size=14)
    assert res["shards"] == 4 and res["dropped"] == 2                 # the paraphrase and the invention
    conv = (tmp_path / "work/drafts/CONVICTIONS.md").read_text()
    assert conv.startswith(distill.MARKER) and "First draft" in conv
    # said in two shards (January and June): one entry, core, dated where it was first said
    assert conv.count("lifestyle") == 1 and "*[history]*" not in conv and "(2025-01-10)" in conv
    lines = (tmp_path / "work/drafts/LINES.md").read_text()
    assert '- "Gas grills are for people who hate weekends" *[history]* (2025-09-14)' in lines
    assert (tmp_path / "work/drafts/CORRECTIONS.md").exists() and not (tmp_path / "work/drafts/IDOLS.md").exists()
    assert len((tmp_path / "work/dropped.jsonl").read_text().splitlines()) == 2


def test_a_flagged_era_never_becomes_core(tmp_path):
    cfg = {"corpus": {"eras": [{"name": "early", "before": "2025-12", "flagged": True}], "last_era": "late"}}
    distill.run(corpus(tmp_path), set(), reader, tmp_path / "work", cfg, size=14)
    assert "*[history]*" in (tmp_path / "work/drafts/CONVICTIONS.md").read_text()


def test_held_out_conversations_and_non_typed_turns_never_reach_the_reader(tmp_path):
    seen = []
    distill.run(corpus(tmp_path), {"c0"}, lambda text, cap: seen.append(text) or [], tmp_path / "w", CFG, size=10_000)
    assert len(seen) == 1 and "2025-01-10" not in seen[0] and "pasted docs" not in seen[0] and "Got it" not in seen[0]


def test_a_read_shard_isnt_read_again(tmp_path):
    calls = []
    def r(text, cap):
        calls.append(1)
        return reader(text, cap)
    p = corpus(tmp_path)
    distill.run(p, set(), r, tmp_path / "work", CFG, size=14)
    distill.run(p, set(), r, tmp_path / "work", CFG, size=14)
    assert len(calls) == 4


def test_without_a_reader_it_only_shards(tmp_path):
    res = distill.run(corpus(tmp_path), set(), None, tmp_path / "work", CFG, size=14)
    assert res == {"turns": 4, "shards": 4, "read": False} and not (tmp_path / "work").exists()


def test_into_persona_keeps_what_you_wrote_above_the_marker(tmp_path):
    (tmp_path / "CONVICTIONS.md").write_text("# Convictions\n\nMine, by hand.\n\n## Distilled from the corpus\n\nold\n")
    distill.into_persona(tmp_path, "CONVICTIONS.md", distill.MARKER + "\n\nnew\n")
    assert (tmp_path / "CONVICTIONS.md").read_text() == "# Convictions\n\nMine, by hand.\n\n## Distilled from the corpus\n\nnew\n"


def test_the_cli_refuses_without_a_holdout_and_shards_with_no_eval(home, capsys):
    (home / "data").mkdir(exist_ok=True)
    corpus(home / "data")
    with pytest.raises(SystemExit, match="run meatbag holdout first"):
        cli.main(["distill", "--reader", "none"])
    assert cli.main(["distill", "--reader", "none", "--no-eval"]) == 0
    err = capsys.readouterr().err
    assert "run meatbag redact first" in err and '"read": false' in err
