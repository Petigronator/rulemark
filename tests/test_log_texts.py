"""I2: the words and the wiring of the viewing log screen (the brief's fixed wording and limits)."""
import json
import re
from pathlib import Path

import pytest

from rulemark.kept_notes import MAX_OWN_RULE

STATIC = Path(__file__).parent.parent / "rulemark" / "static"
DICT = json.loads((STATIC / "i18n.json").read_text(encoding="utf-8"))
LOG_TEXTS = {lang: {key: text for key, text in texts.items() if key.startswith("log.")}
             for lang, texts in DICT.items()}
WINDOWS = ("20m", "today", "7d")


def source(name):
    return (STATIC / name).read_text(encoding="utf-8")


def function(js, name):
    """The text of one top-level JavaScript function."""
    return re.search(rf"^(?:async )?function {name}\(.*?^}}", js, re.DOTALL | re.MULTILINE).group(0)


def filled(text, **values):
    return re.sub(r"\{(\w+)\}", lambda found: values[found.group(1)], text)


# ---------- the approved wording (decisions 35 and 37) ----------

@pytest.mark.parametrize("lang,window,times,expected", [
    ("en", "20m", "14 times", "You switched to ARVO or came back to it 14 times in the last 20 minutes (A to B)."),
    ("en", "today", "once", "You switched to ARVO or came back to it once today (A to B)."),
    ("en", "7d", "2 times", "You switched to ARVO or came back to it 2 times in the last 7 days (A to B)."),
    ("he", "20m", "14 פעמים", "עברת ל-ARVO או חזרת אליה 14 פעמים ב-20 הדקות האחרונות (A עד B)."),
    ("he", "today", "פעם אחת", "עברת ל-ARVO או חזרת אליה פעם אחת היום (A עד B)."),
    ("he", "7d", "2 פעמים", "עברת ל-ARVO או חזרת אליה 2 פעמים ב-7 הימים האחרונים (A עד B)."),
])
def test_the_count_sentence_word_for_word(lang, window, times, expected):
    text = DICT[lang][f"log.count.{window}"]
    assert filled(text, symbol="ARVO", times=times, **{"from": "A", "to": "B"}) == expected


def test_the_honesty_and_one_second_sentences_word_for_word():
    assert DICT["en"]["log.honesty"] == (
        "Rulemark counts ticker selections and returns to this window; "
        "it cannot see whether you are looking, or what you check elsewhere.")
    assert DICT["he"]["log.honesty"] == (
        "Rulemark סופרת בחירות של סימול וחזרות לחלון הזה. היא לא יכולה לראות אם הסתכלת, או מה בדקת במקום אחר.")
    assert DICT["en"]["log.one_second"] == (
        "Actions within one second of the first count once, for the last ticker selected.")
    assert DICT["he"]["log.one_second"] == (
        "פעולות בתוך שנייה אחת מהראשונה נספרות פעם אחת, לסימול האחרון שנבחר.")


# ---------- words that must not appear ----------

def test_opened_appears_only_in_the_name_of_the_screen():
    for text in LOG_TEXTS["en"].values():
        assert not re.search(r"\bopen", text, re.IGNORECASE), text
    for text in LOG_TEXTS["he"].values():
        assert "פתיח" not in text.replace("יומן פתיחות", ""), text


def test_my_rule_is_never_called_a_level_or_a_message():
    for lang, words in (("en", ("level", "message")), ("he", ("רמה", "רמת", "הודעה"))):
        for text in LOG_TEXTS[lang].values():
            assert not any(word in text.lower() for word in words), text


def test_no_judgement_of_the_number():
    for lang, words in (("en", ("often", "too many", "stress", "usual than", "more than usual", "score")),
                        ("he", ("הרבה", "מהרגיל", "לחץ", "ציון", "יותר מדי"))):
        for text in LOG_TEXTS[lang].values():
            assert not any(word in text.lower() for word in words), text


def test_the_public_edition_never_mentions_30_days():
    for lang in DICT:
        for key in ("log.question_text.public", "log.erased.public"):
            assert "{days}" not in DICT[lang][key] and "30" not in DICT[lang][key]


def test_the_hebrew_speaks_to_one_person():
    """COO note 1: the app says "you" in the singular."""
    for text in LOG_TEXTS["he"].values():
        assert not re.search(r"עברתם|חזרתם|תבחרו|תענו|כתבתם|נסו |שלכם", text), text


# ---------- texts and code agree ----------

def test_every_text_of_the_screen_exists_and_is_used():
    code = source("log.js") + source("log_view.js") + source("index.html")
    used = set(re.findall(r'"(log\.[a-z_.0-9]+)"', code))
    used |= {f"log.{kind}.{window}" for kind in ("count", "off", "list") for window in WINDOWS}
    used |= {f"log.{kind}.{edition}" for kind in ("question_text", "erased") for edition in ("personal", "public")}
    used |= {f"log.error.{code}" for code in ("blank", "too_long")}
    assert used == set(LOG_TEXTS["en"])


def test_the_length_limit_is_the_same_everywhere():
    assert f"OWN_RULE_MAX = {MAX_OWN_RULE};" in source("log.js")
    assert str(MAX_OWN_RULE) in DICT["en"]["log.error.too_long"]


def test_the_rule_field_is_empty_without_an_example():
    assert "placeholder" not in source("log_view.js")


def test_both_answers_look_the_same_and_none_is_marked():
    """Same maker, same class, no highlighting: the question must not push to an answer."""
    question = function(source("log_view.js"), "questionParts")
    assert re.search(r'logButton\("log\.yes", [^\n]*\),\s*logButton\("log\.no", [^\n]*\)', question)
    assert not re.search(r"active|autofocus|focus\(", question)


# ---------- what counts as a check ----------

def test_only_the_two_row_listeners_count_a_selection():
    scripts = {path.name: path.read_text(encoding="utf-8") for path in STATIC.glob("*.js")}
    calls = {name: len(re.findall(r"(?<!function )\buserSelect\(", js)) for name, js in scripts.items()}
    assert {name: n for name, n in calls.items() if n} == {"watchlist.js": 2}
    assert "event.repeat" in scripts["watchlist.js"]  # a held key is one action


def test_the_automatic_selection_at_launch_does_not_count():
    assert "select(firstStock.symbol)" in function(source("app.js"), "main")


def test_a_return_does_not_count_while_the_log_covers_the_ticker():
    assert "if (!log.isShown) recordCheck(\"return\")" in function(source("log.js"), "onWindowReturn")


def test_dates_always_show_the_year():
    """Roy, 2026-12-18: "the year is a must"."""
    assert "getFullYear()" in function(source("helpers.js"), "pcDate")
