"""select on invented turns (Gregiverse): what you typed is kept, the AI's words and pastes are marked."""
import json

from meatbag import cli, select_typed as sel
from meatbag.adapters import turn

AI = ("Here's a tiered RSVP plan: confirm by Thursday, bring one dish each, and keep the grill "
      "schedule posted on the fridge so nobody argues about burgers at the last minute.")


def conv(*pairs, cid="c1"):
    out, i = [], 0
    for role, text in pairs:
        out.append(turn("claude", cid, "BBQ", i, None, "self" if role == "me" else "claude",
                        "self" if role == "me" else "assistant", "private", text))
        i += 1
    return out


def kinds(turns):
    return [t["kind"] for t in sel.select(turns, owner="Pat") if t["role"] == "self"]


def test_an_ai_draft_pasted_back_is_an_echo_and_keeps_nothing_as_yours():
    ts = conv(("ai", AI), ("me", "love it: " + AI))
    got = list(sel.select(ts, owner="Pat"))
    assert got[1]["kind"] == "echo" and got[1]["meta"]["typed"] == "" and got[1]["meta"]["echo_share"] >= 0.6
    assert got[0]["kind"] is None                                   # the AI's turn is context, never yours


def test_your_own_reply_to_the_ai_is_typed():
    assert kinds(conv(("ai", AI), ("me", "No dishes. Uncle Ray brings brisket and that's the whole plan, trust me on this."))) == ["typed"]


def test_line_by_line_a_quoted_or_echoed_line_comes_out_and_your_lines_stay():
    mine = ("> confirm by Thursday, bring one dish each\n"
            "Thursday is too early, Ray never answers before Friday.\n"
            "keep the grill schedule posted on the fridge so nobody argues about burgers\n"
            "Also no fridge schedule, we're not animals.")
    t = list(sel.select(conv(("ai", AI), ("me", mine)), owner="Pat"))[1]
    assert t["kind"] == "typed"
    assert t["meta"]["typed"] == ("Thursday is too early, Ray never answers before Friday.\n"
                                  "Also no fridge schedule, we're not animals.")
    assert t["meta"]["lines_out"] == {"quote": 1, "echo": 1}


def test_pastes_and_quotes_are_marked():
    code = "```\nrsvp = confirm(by='thu')\n```"
    third = "Pat said the barbecue starts at three and Pat wants everyone there by two thirty sharp."
    quoted = "> one\n> two\n> three\nyes"
    assert kinds(conv(("ai", AI), ("me", code), ("me", third), ("me", quoted))) == ["paste", "paste", "quote"]


def test_echo_is_against_the_ai_turn_in_the_same_conversation_only():
    a = conv(("ai", AI), cid="c1")
    b = conv(("me", AI), cid="c2")                                  # same words, a different conversation
    assert kinds(a + b) == ["typed"]


def test_v1_turns_select_too():
    v1 = [{"source": "claude", "conv_id": "c", "idx": 0, "role": "assistant", "text": AI},
          {"source": "claude", "conv_id": "c", "idx": 1, "role": "human", "text": "thanks! " + AI}]
    assert [t.get("kind") for t in sel.select(v1, owner="Pat")] == [None, "echo"]


def test_the_cli_reads_turns_and_writes_selected_into_the_home(home, capsys):
    (home / "data").mkdir(exist_ok=True)
    rows = conv(("ai", AI), ("me", "love it: " + AI), ("me", "Brisket. Only brisket. Ray is handling it."))
    (home / "data/turns.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert cli.main(["select"]) == 0
    out = [json.loads(l) for l in (home / "data/selected.jsonl").read_text().splitlines()]
    assert [r["kind"] for r in out] == [None, "echo", "typed"] and len(out) == 3
    assert "echo" in capsys.readouterr().err
