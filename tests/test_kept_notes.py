"""I2: what is kept after closing in every edition: the answer about recording, and "My rule"."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from rulemark.app import create_app
from rulemark.config import Settings
from rulemark.demo import DemoProvider
from rulemark.kept_notes import MAX_OWN_RULE, KeptNotes, OwnRuleError
from rulemark.rules import RuleBook

HEBREW_RULE = "  לא יותר מפעם בשעה.\nובלי יוצא מן הכלל  "


# ---------- the answer ----------

def test_nobody_has_answered_at_first():
    assert KeptNotes().answer("roy", "personal") is None


@pytest.mark.parametrize("answer", [True, False])
def test_the_answer_survives_a_restart(tmp_path, answer):
    path = tmp_path / "r.sqlite"
    notes = KeptNotes(path)
    notes.save_answer("roy", "personal", answer)
    notes.close()
    assert KeptNotes(path).answer("roy", "personal") is answer


def test_the_answer_can_change():
    notes = KeptNotes()
    notes.save_answer("roy", "personal", True)
    notes.save_answer("roy", "personal", False)
    assert notes.answer("roy", "personal") is False


def test_the_answer_is_separate_for_each_edition_and_user():
    """A yes to "erased when you close" is not a yes to "kept for 30 days"."""
    notes = KeptNotes()
    notes.save_answer("roy", "public", True)
    assert notes.answer("roy", "personal") is None
    assert notes.answer("dana", "public") is None
    assert notes.answers("public") == {"roy": True}


# ---------- "My rule" ----------

def test_a_rule_is_kept_word_for_word_after_a_restart(tmp_path):
    path = tmp_path / "r.sqlite"
    notes = KeptNotes(path, now_ms=lambda: 1234)
    notes.save_own_rule("roy", "ARVO", HEBREW_RULE)
    notes.close()
    assert KeptNotes(path).own_rules("roy") == {"ARVO": {"text": HEBREW_RULE, "saved": 1234}}


def test_there_is_one_rule_per_ticker_and_saving_again_replaces_it():
    times = iter([1, 2, 3])
    notes = KeptNotes(now_ms=lambda: next(times))
    notes.save_own_rule("roy", "ARVO", "first")
    notes.save_own_rule("roy", "BLTX", "other")
    notes.save_own_rule("roy", "ARVO", "second")
    assert notes.own_rules("roy") == {"ARVO": {"text": "second", "saved": 3},
                                      "BLTX": {"text": "other", "saved": 2}}


@pytest.mark.parametrize("text,code", [("", "blank"), (" \n\t", "blank"), ("x" * (MAX_OWN_RULE + 1), "too_long")])
def test_a_blank_or_too_long_rule_is_refused(text, code):
    notes = KeptNotes()
    with pytest.raises(OwnRuleError) as err:
        notes.save_own_rule("roy", "ARVO", text)
    assert err.value.code == code
    assert notes.own_rules("roy") == {}


def test_the_longest_allowed_rule_is_500_characters():
    notes = KeptNotes()
    notes.save_own_rule("roy", "ARVO", "א" * 500)
    assert len(notes.own_rules("roy")["ARVO"]["text"]) == 500


def test_users_cannot_see_or_delete_each_others_rules():
    notes = KeptNotes()
    notes.save_own_rule("roy", "ARVO", "mine")
    assert notes.own_rules("dana") == {}
    notes.delete_own_rule("dana", "ARVO")
    assert "ARVO" in notes.own_rules("roy")


def test_a_deleted_rule_leaves_no_text_in_the_file(tmp_path):
    path = tmp_path / "r.sqlite"
    notes = KeptNotes(path)
    notes.save_own_rule("roy", "ARVO", "a very private rule")
    notes.delete_own_rule("roy", "ARVO")
    notes.close()
    assert b"very private" not in path.read_bytes()


def test_levels_and_messages_in_the_same_file_stay_as_they_were(tmp_path):
    path = tmp_path / "r.sqlite"
    levels, notes = RuleBook(path), KeptNotes(path)
    saved = levels.add("roy", "ARVO", 95.0, 100.0, note="my message")
    notes.save_own_rule("roy", "ARVO", "my rule")
    notes.delete_own_rule("roy", "ARVO")
    assert levels.rules_of("roy") == [saved]
    tables = sqlite3.connect(path).execute("SELECT name FROM sqlite_master WHERE name = 'rules'")
    assert len(tables.fetchall()) == 1


# ---------- over HTTP ----------

@pytest.fixture
def client():
    app = create_app(Settings(_env_file=None), DemoProvider(speed=3000.0), demo=True)
    with TestClient(app) as test_client:
        yield test_client


def test_a_rule_can_be_written_before_any_answer_and_for_a_ticker_never_viewed(client):
    assert client.put("/api/log/rules/bltx", json={"text": HEBREW_RULE}).status_code == 204
    (card,) = client.get("/api/log").json()["cards"]
    assert (card["symbol"], card["rule"]["text"]) == ("BLTX", HEBREW_RULE)
    assert client.delete("/api/log/rules/BLTX").status_code == 204
    assert client.get("/api/log").json()["cards"] == []


def test_refused_rules_come_back_with_a_code_the_screen_can_translate(client):
    answer = client.put("/api/log/rules/ARVO", json={"text": "  "})
    assert (answer.status_code, answer.json()["detail"]) == (422, "blank")
    assert client.put("/api/log/rules/NOPE", json={"text": "x"}).status_code == 404
