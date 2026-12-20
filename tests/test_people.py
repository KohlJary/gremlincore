"""The people graph (invented: Pat's corpora, Sam on two platforms, Ray once). Merges are
proposed, never made for you, and no name rides in a turn."""
import json

import pytest

from meatbag import cli, people
from meatbag.adapters import speaker_id, turn
from meatbag.redact import redact
from meatbag.select_typed import select


def other(source, conv, idx, who, text="see you saturday"):
    return turn(source, conv, "", idx, None, who, "other", "group", text)


def corpus():
    return [
        turn("discord", "d1", "", 0, None, "self", "self", "group", "bring chairs"),
        other("discord", "d1", 1, "SamTheGrill#4821"),
        other("discord", "d1", 2, "SamTheGrill#4821", "and the cooler"),
        other("mail", "m1", 0, "samthegrill@example.org"),
        other("mail", "m2", 0, "ray@example.org"),
        other("bluesky", "b1", 0, "@al.example"),
    ]


def test_a_handle_seen_twice_is_one_candidate():
    g = people.empty("Pat")
    n = people.ingest(g, corpus(), {})
    assert n["handles"] == 4
    assert people.resolve(g, "discord", "SamTheGrill#4821") != people.resolve(g, "mail", "samthegrill@example.org")


def test_matching_proposes_and_never_merges():
    g = people.empty("Pat")
    people.ingest(g, corpus(), {})
    q = people.propose(g)
    sam = {people.resolve(g, "discord", "SamTheGrill#4821"), people.resolve(g, "mail", "samthegrill@example.org")}
    assert [{e["a"], e["b"]} for e in q] == [sam]           # Ray and al match nobody
    assert not g["merged"]


def test_short_keys_propose_nothing():
    assert people.match_keys("@al") == [] and people.match_keys("Al#1234") == []
    assert people.match_keys("SamTheGrill#4821") == people.match_keys("samthegrill@example.org") == ["samthegrill"]


def test_a_merge_gives_every_handle_one_hash_and_a_no_is_remembered():
    g = people.empty("Pat")
    people.ingest(g, corpus(), {})
    (e,) = people.propose(g)
    people.merge(g, e["a"], e["b"], "test")
    h1 = people.speaker_for(g, "discord", "SamTheGrill#4821")
    assert h1 == people.speaker_for(g, "mail", "samthegrill@example.org") and h1.startswith("e:")
    assert people.propose(g) == []

    g2 = people.empty("Pat")
    people.ingest(g2, corpus(), {})
    (e,) = people.propose(g2)
    g2["declined"].append(sorted((e["a"], e["b"])))
    assert people.propose(g2) == []


def test_the_hash_is_not_the_handle_hash_and_carries_no_name():
    g = people.empty("Pat")
    people.ingest(g, corpus(), {})
    h = people.speaker_for(g, "mail", "ray@example.org")
    assert h != speaker_id("mail", "ray@example.org") and "ray" not in h


def test_a_confirmed_voice_is_its_own_entity_related_to_you():
    g = people.empty("Pat")
    n = people.ingest(g, [], {"g1:7": "Sam", "g1:4": "self"})
    assert n["voices"] == 1
    eid = people.resolve(g, people.VOICE, "Sam")
    assert {"a": eid, "b": people.SELF, "type": "voice_on_account"}.items() <= g["relationships"][0].items()
    assert people.resolve(g, people.VOICE, "self") is None


def test_the_subject_is_never_proposed_and_merges_into_self_keep_self():
    g = people.empty("Pat")
    people.ingest(g, [other("discord", "d1", 0, "Pat")], {})
    assert people.propose(g) == []
    eid = people.resolve(g, "discord", "Pat")
    assert people.merge(g, eid, people.SELF, "test") == people.SELF


def test_select_and_redact_use_the_graph(home):
    g = people.empty("Pat")
    people.ingest(g, corpus(), {"g1:1": "Sam"})
    (e,) = people.propose(g)
    people.merge(g, e["a"], e["b"], "test")
    red = list(redact(corpus(), graph=g))
    sam = people.speaker_for(g, "discord", "SamTheGrill#4821")
    assert red[1]["speaker"] == red[3]["speaker"] == sam
    assert red[4]["speaker"].startswith("e:") and "ray" not in json.dumps(red[4]).lower()
    unknown = list(redact([other("mail", "m9", 0, "new@example.org")], graph=g))[0]
    assert unknown["speaker"] == speaker_id("mail", "new@example.org")   # not in the graph: as before
    mine = [turn("gpt", "g1", "", 0, None, "self", "self", "private", "hi"),
            turn("gpt", "g1", "", 1, None, "self", "self", "private", "Sam here lol")]
    got = list(select(mine, owner="Pat", decided={"g1:1": "Sam"}, graph=g))
    assert got[1]["speaker"] == people.speaker_for(g, people.VOICE, "Sam")
    assert list(select(mine, owner="Pat", decided={"g1:1": "Sam"}))[1]["speaker"] == speaker_id("voice", "Sam")


def test_the_cli_builds_queues_decides_and_redact_reads_it(home, capsys):
    (home / "data").mkdir(exist_ok=True)
    (home / "data/turns.jsonl").write_text("".join(json.dumps(t) + "\n" for t in corpus()))
    cli.main(["people"])
    assert "1 possible merges" in capsys.readouterr().err
    q = [json.loads(l) for l in (home / "data/people/queue.jsonl").read_text().splitlines()]
    with pytest.raises(SystemExit, match="isn't in the queue"):
        cli.main(["people", "decide", "m000000", "yes"])
    cli.main(["people", "decide", q[0]["ref"], "yes"])
    assert (home / "data/people/queue.jsonl").read_text() == ""
    g = people.load()
    ray = people.resolve(g, "mail", "ray@example.org")
    cli.main(["people", "type", ray, "org"])
    assert people.load()["entities"][ray]["type"] == "org"
    cli.main(["people"])                                   # again: nothing new, the merge holds
    assert "0 new handles" in capsys.readouterr().err
    capsys.readouterr()
    cli.main(["people", "list"])
    assert "samthegrill@example.org" in capsys.readouterr().out
    (home / "data/selected.jsonl").write_text((home / "data/turns.jsonl").read_text())
    cli.main(["redact"])
    rows = [json.loads(l) for l in (home / "data/redacted.jsonl").read_text().splitlines()]
    assert rows[1]["speaker"] == rows[3]["speaker"] and rows[1]["speaker"].startswith("e:")
    assert not any("sam" in r["speaker"].lower() for r in rows)


def test_a_manual_merge_and_an_unknown_id(home):
    (home / "data").mkdir(exist_ok=True)
    (home / "data/turns.jsonl").write_text("".join(json.dumps(t) + "\n" for t in corpus()))
    cli.main(["people"])
    g = people.load()
    al, ray = people.resolve(g, "bluesky", "@al.example"), people.resolve(g, "mail", "ray@example.org")
    cli.main(["people", "merge", al, ray])
    assert people.speaker_for(people.load(), "mail", "ray@example.org") == people.speaker_for(people.load(), "bluesky", "@al.example")
    with pytest.raises(SystemExit, match="no entity"):
        cli.main(["people", "merge", al, "nobody"])
