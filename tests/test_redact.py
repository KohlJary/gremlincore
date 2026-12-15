"""Mechanical redaction on invented text (Gregiverse): contact details and listed names out."""
import json

from meatbag import cli
from meatbag.adapters import turn
from meatbag.redact import names_pattern, redact, redact_text


def test_contact_details_become_placeholders_and_are_only_counted():
    text, c = redact_text("Ray: ray@example.invalid, +1 (555) 123-4567, 5551234567, @ray_grills")
    assert text == "Ray: [email], [phone], [phone], [@handle]"
    assert c == {"email": 1, "phone": 2, "handle": 1}


def test_dates_years_versions_and_small_numbers_stay():
    s = "From 1999-2003, on 2025-07-04 and 07/04/2025, Python 3.12.1, 12 guests, order 12345."
    assert redact_text(s)[0] == s


def test_listed_names_go_whole_word_any_case():
    pat = names_pattern(["Ray", "Aunt Linda"])
    assert redact_text("RAY told aunt linda; Raymond didn't", pat)[0] == "[person] told [person]; Raymond didn't"
    assert names_pattern([" ", ""]) is None


def test_turns_keep_no_names_of_other_people():
    other = turn("discord", "d1", "Ray's grill night", 0, None, "Ray#0001", "other", "group",
                 "bring charcoal, ray@example.invalid")
    other["meta"]["typed"] = "bring charcoal, ray@example.invalid"
    mine = turn("discord", "d1", "", 1, None, "self", "self", "group", "Ray, no gas grills.")
    a, b = list(redact([other, mine], ["Ray"]))
    assert a["speaker"].startswith("h:") and "Ray" not in json.dumps(a)
    assert a["meta"]["redacted"] == {"email": 1, "speaker": 1, "name": 1}
    assert b["text"] == "[person], no gas grills." and b["speaker"] == "self"


def test_the_cli_reads_selected_and_uses_the_homes_names(home, capsys):
    (home / "gremlin.toml").write_text((home / "gremlin.toml").read_text() +
                                       '\n[filters]\nredact_names = ["Uncle Ray"]\n')
    (home / "data").mkdir(exist_ok=True)
    rows = [turn("claude", "c1", "", 0, None, "self", "self", "private", "Uncle Ray's number is 555-123-4567")]
    (home / "data/selected.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert cli.main(["redact"]) == 0
    out = json.loads((home / "data/redacted.jsonl").read_text())
    assert out["text"] == "[person]'s number is [phone]"
    assert "name" in capsys.readouterr().err
