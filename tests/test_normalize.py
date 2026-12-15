"""normalize on tiny synthetic exports (tests/fixtures; invented, Gregiverse)."""
import json
import zipfile
from pathlib import Path

from meatbag import normalize

FX = Path(__file__).parent / "fixtures"


def test_claude_export():
    ts = list(normalize.turns(FX / "claude_export.json"))
    assert [t["source"] for t in ts] == ["claude"] * 6
    c1 = [t for t in ts if t["conv_id"] == "c-0001"]
    assert [t["role"] for t in c1] == ["self", "assistant", "self", "assistant"]  # the blank turn is skipped
    assert [t["idx"] for t in c1] == [0, 1, 2, 3]
    assert c1[1]["text"].startswith("Great! A tiered RSVP")  # text from content blocks
    assert c1[2]["text"].endswith("nobody suggests Boca.")
    assert c1[0]["title"] == "Barbecue logistics" and c1[0]["meta"]["summary"].startswith("Planning")
    assert {(t["speaker"], t["audience"], t["kind"], t["schema"]) for t in c1} == \
        {("self", "private", None, 2), ("claude", "private", None, 2)}


def test_chatgpt_export_follows_the_visible_branch():
    ts = list(normalize.turns(FX / "chatgpt_export.json"))
    assert [t["role"] for t in ts] == ["self", "assistant", "self", "assistant"]  # no system turn
    assert all(t["source"] == "gpt" and t["conv_id"] == "g-0001" for t in ts)
    assert "OLD BRANCH" not in " ".join(t["text"] for t in ts)
    assert ts[-1]["text"] == "Bounce first, minutes later. Got it."
    assert ts[0]["ts"].startswith("2024-12-24") and ts[0]["meta"]["conv_created"].startswith("2024-12-24")
    assert ts[1]["speaker"] == "chatgpt"


def test_zip_and_cli_write_turns_into_the_home(home, tmp_path):
    z = tmp_path / "export.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.write(FX / "claude_export.json", "data-2026/conversations.json")
    normalize.main([str(z), str(FX / "chatgpt_export.json")])
    rows = [json.loads(l) for l in (home / "data/turns.jsonl").read_text().splitlines()]
    assert len(rows) == 10 and {r["source"] for r in rows} == {"claude", "gpt"}


def test_each_export_finds_its_adapter_and_a_stranger_file_is_refused(tmp_path):
    from meatbag import adapters
    assert adapters.detect(FX / "claude_export.json").name == "claude"
    assert adapters.detect(FX / "chatgpt_export.json").name == "gpt"
    other = tmp_path / "notes.json"
    other.write_text('{"not": "an export"}')
    import pytest
    with pytest.raises(ValueError, match="not an export meatbag can read yet"):
        adapters.detect(other)
    empty = tmp_path / "conversations.json"
    empty.write_text("[]")
    assert list(normalize.turns(empty)) == []        # no conversations is no turns, as in v1


def test_v1_turns_still_read_as_the_subjects():
    from meatbag.adapters import is_assistant, is_self
    assert is_self({"role": "human"}) and is_self({"role": "self"}) and not is_self({"role": "other"})
    assert is_assistant({"role": "assistant"}) and not is_assistant({"role": "self"})


def test_the_schema_refuses_what_it_doesnt_know_and_hashes_other_people():
    import pytest
    from meatbag.adapters import speaker_id, turn
    with pytest.raises(ValueError, match="role"):
        turn("x", "c", "", 0, None, "self", "human", "private", "hi")
    with pytest.raises(ValueError, match="audience"):
        turn("x", "c", "", 0, None, "self", "self", "everyone", "hi")
    h = speaker_id("discord", "somebody#1234")
    assert h.startswith("h:") and "somebody" not in h and h == speaker_id("discord", "somebody#1234")
    assert turn("x", "c", "", 0, None, "self", "self", "dm", "hi", note="")["meta"] == {}
