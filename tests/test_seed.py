"""Seeding the said and landed ledgers from a distill run (invented corpus, Gregiverse)."""
import json

from meatbag import distill, seed
from meatbag.adapters import turn


def _t(cid, idx, ts, role, text, kind="typed"):
    who = {"self": "self", "assistant": "claude", "other": "h:ab12"}[role]
    r = turn("claude", cid, "", idx, ts, who, role, "private", text, kind=kind)
    if role == "self":
        r["meta"]["typed"] = text
    return r


def conv(cid, ts, *pairs):
    rows = []
    for i, (role, text) in enumerate(pairs):
        rows.append(_t(cid, i, ts, role, text))
    return rows


AI_LINE = "Uncle Ray brings the folding chair every year, so the invite should say so."


def rows():
    return (conv("c1", "2025-02-01", ("self", "Draft the cookout invite."), ("assistant", AI_LINE),
                 ("self", "Ha, nailed it. That's the one."))
            + conv("c2", "2025-03-01", ("self", "Write the menu."), ("assistant", "Here's a menu."),
                   ("self", "No, that's the corporate version. Say it like you'd say it at the grill."))
            + conv("c3", "2025-04-01", ("self", "Another draft."), ("assistant", "Draft two."),
                   ("self", "I like it but the tone is off."))                  # praise with a but: not landed
            + conv("c4", "2025-05-01", ("assistant", "Want a playlist too?"),
                   ("self", "Perfect " + "word " * 40))                          # too long to be a "that's it"
            + conv("c5", "2025-06-01", ("self", "Who's on sides?"), ("other", "Me, nailed it last year")))


def test_landed_keeps_the_subjects_words_and_points_at_the_ai_turn_never_copies_it():
    got = seed.landed(rows(), held=set())
    assert [e["words"] for e in got] == ["Ha, nailed it. That's the one."]
    e = got[0]
    assert e["evidence"] == {"conv_id": "c1", "ai_idx": 1} and e["date"] == "2025-02-01"
    assert e["what"] is None and e["move"] is None and e["kind"] == "liked"
    assert "Uncle Ray" not in json.dumps(got)                                   # never the AI's text


def test_landed_skips_held_out_conversations_and_pasted_turns():
    rs = rows()
    assert seed.landed(rs, held={"c1"}) == []
    for r in rs:
        if r["conv_id"] == "c1" and r["idx"] == 2:
            r["kind"] = "paste"
    assert seed.landed(rs, held=set()) == []


def test_said_takes_only_corrections_and_leaves_the_rule_to_the_subject():
    merged = [{"kind": "correction", "quote": "that's the corporate version", "ts": "2025-03-01T10:00",
               "conv_id": "c2", "idx": 2, "standing": "history"},
              {"kind": "conviction", "quote": "Brisket is a lifestyle", "ts": "2025-01-10"}]
    got = seed.said(merged)
    assert len(got) == 1 and got[0]["words"] == "that's the corporate version"
    assert got[0]["date"] == "2025-03-01" and got[0]["use"] is None and got[0]["about"] is None
    assert got[0]["seeded"] == seed.SEEDED


def test_into_ledger_continues_ids_and_never_adds_the_same_words_twice(tmp_path):
    led = tmp_path / "ledger" / "said.jsonl"
    led.parent.mkdir()
    led.write_text(json.dumps({"id": 7, "date": "2025-01-01", "words": "Gremlin is the floor.", "use": "x"}) + "\n")
    cands = [{"words": "gremlin is the floor"}, {"words": "Say it at the grill."}, {"words": "say it at the grill"}]
    assert seed.into_ledger(cands, led) == 1
    es = seed.read_jsonl(led)
    assert [e["id"] for e in es] == [7, 8] and es[1]["words"] == "Say it at the grill."
    assert seed.into_ledger(cands, led) == 0


def reader(text, cap):
    if "corporate version" in text:
        return [{"quote": "that's the corporate version. Say it like you'd say it at the grill", "kind": "correction"}]
    return []


def test_distill_run_writes_both_candidate_files(tmp_path):
    src = tmp_path / "selected.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in rows()))
    cfg = {"corpus": {"eras": [], "last_era": "all"}}
    res = distill.run(src, set(), reader, tmp_path / "work", cfg)
    assert res["said"] == 1 and res["landed"] == 1
    said = seed.read_jsonl(tmp_path / "work/ledger/said.jsonl")
    assert said[0]["words"].startswith("that's the corporate version") and said[0]["conv_id"] == "c2"
    assert seed.read_jsonl(tmp_path / "work/ledger/landed.jsonl")[0]["evidence"]["conv_id"] == "c1"


def test_the_cli_appends_candidates_to_the_homes_ledger_only_when_asked(home, monkeypatch, capsys):
    from meatbag import cli
    (home / "data").mkdir(exist_ok=True)
    (home / "data/selected.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows()))
    monkeypatch.setattr(distill, "local_reader", lambda model, **kw: reader)
    assert cli.main(["distill", "--no-eval"]) == 0
    assert not (home / "ledger/said.jsonl").exists() and not (home / "ledger/landed.jsonl").exists()
    assert cli.main(["distill", "--no-eval", "--into-ledger"]) == 0
    said, landed = seed.read_jsonl(home / "ledger/said.jsonl"), seed.read_jsonl(home / "ledger/landed.jsonl")
    assert [e["id"] for e in said] == [1] and said[0]["use"] is None
    assert [e["words"] for e in landed] == ["Ha, nailed it. That's the one."]
    assert "write the rule each one sets" in capsys.readouterr().err
    cli.main(["distill", "--no-eval", "--into-ledger"])                         # a rerun adds nothing
    assert len(seed.read_jsonl(home / "ledger/said.jsonl")) == 1
