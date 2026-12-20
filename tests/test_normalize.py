"""normalize on tiny synthetic exports (tests/fixtures; invented, Gregiverse)."""
import json
import zipfile
from pathlib import Path

from meatbag import adapters, normalize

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


def test_claude_code_keeps_only_what_a_person_typed():
    from meatbag import adapters
    ts = list(normalize.turns(FX / "claude_code_session.jsonl"))
    assert adapters.detect(FX / "claude_code_session.jsonl").name == "claude-code"
    mine = [t["text"] for t in ts if t["role"] == "self"]
    assert mine == ["Make the RSVP form ask about dietary needs. Uncle Ray will lie about the brisket.",
                    "Use this list:\n\nbut drop the slaw.", "this grill, not the gas one"]
    assert [t["text"] for t in ts if t["role"] == "assistant"] == ["Added a dietary field to the RSVP form."]
    assert ts[0]["title"] == "bbq-planner" and ts[0]["conv_id"] == "s-0001" and [t["idx"] for t in ts] == [0, 1, 2, 3]
    assert [t["meta"].get("pasted_blocks_removed") for t in ts if t["role"] == "self"] == [None, 1, None]
    headless = adapters.ClaudeCodeLogs(include_headless=True)
    assert "headless prompt from a script" in [t["text"] for t in headless.turns(FX / "claude_code_session.jsonl")]


def test_a_folder_of_session_logs_reads_as_one(tmp_path):
    import shutil
    (tmp_path / "proj").mkdir()
    shutil.copy(FX / "claude_code_session.jsonl", tmp_path / "proj" / "a.jsonl")
    assert len([t for t in normalize.turns(tmp_path) if t["role"] == "self"]) == 3


def test_feeds_are_your_public_writing_as_text():
    rss = list(normalize.turns(FX / "feed.rss.xml"))
    assert len(rss) == 1                                            # the empty post is skipped
    t = rss[0]
    assert (t["source"], t["role"], t["speaker"], t["audience"]) == ("feed", "self", "self", "public")
    assert t["text"] == "Low and slow.\nTwelve hours, no peeking."
    assert t["title"] == "Brisket is a lifestyle" and t["ts"].startswith("2025-07-05")
    assert t["meta"] == {"feed": "Pat Grills", "author": "Pat"} and t["conv_id"] == "https://example.invalid/brisket"
    atom = list(normalize.turns(FX / "feed.atom.xml"))
    assert atom[0]["text"] == "Charcoal. Next question." and atom[0]["ts"] == "2025-08-01T10:00:00Z"


def test_a_markdown_folder_is_your_notes_one_turn_each():
    vault = FX / "vault"
    assert adapters.detect(vault).name == "markdown"
    ts = {t["conv_id"]: t for t in normalize.turns(vault)}
    assert sorted(ts) == ["Grill notes.md", "posts/2025-07-04-brisket.md", "undated.md"]   # no hidden, template or empty
    post = ts["posts/2025-07-04-brisket.md"]
    assert (post["source"], post["role"], post["speaker"]) == ("markdown", "self", "self")
    assert post["audience"] == "public" and post["title"] == "Twelve hours"                # draft: false
    assert post["ts"] == "2025-07-04" and post["meta"] == {"date_from": "file name"}
    assert "my smoker" in post["text"] and "the rub" in post["text"] and "example.invalid" not in post["text"]
    assert "smoke.png" not in post["text"] and "note to self" not in post["text"] and "tags:" not in post["text"]
    assert "> Low and slow" in post["text"]                                                # select takes quotes out
    notes = ts["Grill notes.md"]
    assert notes["audience"] == "private" and notes["ts"] == "2025-03-02" and notes["title"] == "Grill notes"
    assert notes["meta"] == {"date_from": "front matter"}
    assert ts["undated.md"]["ts"] is None and ts["undated.md"]["meta"] == {}                # never the mtime


def test_a_folder_of_claude_code_logs_is_still_claude_code(tmp_path):
    (tmp_path / "README.md").write_text("project notes")
    (tmp_path / "s.jsonl").write_text((FX / "claude_code_session.jsonl").read_text())
    assert adapters.detect(tmp_path).name == "claude-code"


def test_select_takes_a_notes_quoted_lines_out_of_whats_typed():
    from meatbag import select_typed
    post = next(r for r in select_typed.select(normalize.turns(FX / "vault")) if r["conv_id"].startswith("posts/"))
    assert "Brisket is a lifestyle" in post["meta"]["typed"] and "Low and slow" not in post["meta"]["typed"]
