"""Voices on one account (invented: Pat owns it, Sam borrows it). Proposed, never decided for you."""
import json

import pytest

from meatbag import cli, voices
from meatbag.adapters import turn
from meatbag.select_typed import select

PAT = ["I think the grill schedule should be posted on Thursday, because the family needs a day to plan around it.",
       "The brisket needs twelve hours, and I would rather start it at night than rush it in the morning.",
       "We should keep the guest list at twelve, since the yard only fits that many chairs comfortably.",
       "I have a plan for the rain: the garage holds the tables, and the grill stays under the awning."]
SAM = ["Sam here!! lol ok so like the party is gonna be SO fun omg",
       "it's Sam typing, lol can we like get a bouncy castle?? pls pls",
       "Sam here lol!! i literally want the cake to be blue ok"]
SAM_UNLABELED = "lol ok can we like actually get the blue cake?? pls!! it's gonna be SO fun omg"


def turns():
    out, i = [], 0
    for text in PAT + SAM + [SAM_UNLABELED]:
        out.append(turn("gpt", "g1", "", i, None, "self", "self", "private", text))
        i += 1
    return out


def test_declared_names_and_not_names():
    assert voices.declared("Sam here, borrowing the laptop", "Pat") == "Sam"
    assert voices.declared("hi it's Sam typing", "Pat") == "Sam"
    assert voices.declared("It's Pat here", "Pat") is None            # the owner isn't another voice
    assert voices.declared("I'm Sorry about the brisket", "Pat") is None
    assert voices.declared("The brisket is late", "Pat") is None


def test_declarations_and_a_lookalike_are_proposed_and_the_owner_is_not():
    q = voices.scan(turns(), "Pat")
    by = {e["ref"]: e for e in q}
    assert {by[f"g1:{i}"]["why"] for i in (4, 5, 6)} == {"declared"}
    assert by["g1:7"]["proposed"] == "Sam" and by["g1:7"]["why"] == "fingerprint"
    assert not any(f"g1:{i}" in by for i in range(4))


def test_nothing_leaves_your_mouth_until_you_decide():
    ts = turns()
    assert all(t["role"] == "self" for t in select(ts, owner="Pat"))
    got = list(select(ts, owner="Pat", decided={"g1:7": "Sam", "g1:4": "self"}))
    assert got[7]["role"] == "other" and got[7]["speaker"].startswith("h:") and got[7]["kind"] is None
    assert "Sam" not in json.dumps(got[7]["speaker"]) and got[4]["role"] == "self"


def test_the_cli_queues_decides_and_select_applies_it(home, capsys):
    (home / "data").mkdir(exist_ok=True)
    (home / "data/turns.jsonl").write_text("".join(json.dumps(t) + "\n" for t in turns()))
    cli.main(["voices"])
    assert "Sam" in capsys.readouterr().err
    cli.main(["voices", "decide", "g1:7", "Sam"])
    with pytest.raises(SystemExit, match="isn't in the queue"):
        cli.main(["voices", "decide", "g1:0", "Sam"])
    cli.main(["select"])
    rows = [json.loads(l) for l in (home / "data/selected.jsonl").read_text().splitlines()]
    assert rows[7]["role"] == "other" and rows[0]["role"] == "self"
