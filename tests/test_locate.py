"""Locating quotes by text, and quotecheck's outer quotes (invented, Gregiverse)."""
from meatbag.adapters import turn
from meatbag.locate import Index, locate_all
from meatbag.quotecheck import spans

TURNS = [
    turn("claude", "c1", "", 0, "2025-07-01", "self", "self", "private", "Brisket is a lifestyle, not a meal. Twelve hours, no peeking."),
    turn("claude", "c1", "", 1, "2025-07-01", "claude", "assistant", "private", "Brisket is a lifestyle, not a meal, as you said."),
    turn("claude", "c2", "", 3, "2025-08-02", "self", "self", "private", "Charcoal. Next question. Gas is for people who hate weekends."),
    {"source": "gpt", "conv_id": "g1", "idx": 5, "ts": "2024-12-24", "role": "human",   # a v1 turn
     "text": "Uncle Ray will lie about the brisket, every single year."},
]


def test_the_quote_is_found_where_it_was_said_and_the_readers_pointer_is_thrown_away():
    kept, dropped = locate_all([
        {"quote": "brisket is a lifestyle, not a meal", "conv_id": "c9", "idx": 99, "kind": "conviction"},
        {"quote": "Gas is for people who hate weekends", "date": "1999-01-01"},
        {"quote": "Uncle Ray will lie about the brisket"},
    ], Index(TURNS))
    assert not dropped
    assert (kept[0]["conv_id"], kept[0]["idx"], kept[0]["kind"]) == ("c1", 0, "conviction")   # not the AI's echo
    assert (kept[1]["conv_id"], kept[1]["ts"]) == ("c2", "2025-08-02") and "date" not in kept[1]
    assert kept[2]["source"] == "gpt" and kept[2]["score"] == 1.0


def test_a_quote_that_cant_be_found_is_dropped_not_repaired():
    kept, dropped = locate_all([{"quote": "Brisket is a lifestyle choice for winners only"},
                                {"quote": "too short"}], Index(TURNS))
    assert kept == [] and len(dropped) == 2


def test_an_entrys_outer_quote_keeps_a_quote_inside_it():
    text = ('- "He told me "no brisket" twice, then brought brisket" (2025-07-04)\n'
            '- "Charcoal. Next question. Gas is for people who hate weekends." *(not verbatim)* (2025-08-02)\n'
            'Prose quoting "a span that is long enough to check here" too.\n')
    got = spans(text)
    assert [q for _, _, q in got] == ['He told me "no brisket" twice, then brought brisket',
                                      "Charcoal. Next question. Gas is for people who hate weekends.",
                                      "a span that is long enough to check here"]
    assert text[got[1][1]:got[1][1] + 4] == " *(n"                # the mark goes right after the outer quote


def test_two_quotes_on_one_entry_each_end_at_their_own_date():
    text = '- "Brisket is not a side dish, it is the plan" (2025-07-01), next to "slaw is optional and always will be" (2025-07-02)\n'
    assert [q for _, _, q in spans(text)] == ["Brisket is not a side dish, it is the plan",
                                              "slaw is optional and always will be"]
