"""Every word the user can read is checked against the banned-word list (plan 4d).

Covers: both languages of i18n.json, the HTML, the manifest, string literals in
app.js, and the text the server itself sends (fictional company names, the app
title, labels in API responses). Also checks that both languages are complete and
that every number shown in "how is this calculated?" has a label.
"""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rulemark.app import create_app
from rulemark.banned_words import find_banned
from rulemark.config import Settings
from rulemark.demo import DEMO_NAMES, DemoProvider

STATIC = Path(__file__).parent.parent / "rulemark" / "static"
DICT = json.loads((STATIC / "i18n.json").read_text(encoding="utf-8"))


# ---------- the checker itself ----------

@pytest.mark.parametrize("text", [
    "Buy now", "You should sell", "A great opportunity", "Bullish and strong", "Weak hands",
    "Exit target reached", "overbought", "The entry point", "Sells at open",
    "כדאי לקנות", "מומלץ", "זו הזדמנות", "ההמלצה שלנו", "כניסה לפוזיציה", "מניה חזקה",
])
def test_the_checker_catches_recommendation_wording(text):
    assert find_banned(text), text


@pytest.mark.parametrize("text", [
    "Volatility 30d, annualised", "Information only. Not investment advice.",
    "Largest intraday drawdown today", "בטא מול DMX", "מידע בלבד. אין בכך ייעוץ השקעות.",
    "תנודתיות 30 ימים, שנתית", "Boltix Energy", "Trades today",
])
def test_the_checker_leaves_plain_facts_alone(text):
    assert find_banned(text) == []


# ---------- the shipped text ----------

def test_both_languages_have_exactly_the_same_keys():
    assert set(DICT["en"]) == set(DICT["he"])
    assert all(isinstance(v, str) and v.strip() for lang in DICT.values() for v in lang.values())


def test_no_banned_word_in_any_ui_string_in_either_language():
    found = {(lang, key): find_banned(text)
             for lang, strings in DICT.items() for key, text in strings.items()
             if find_banned(text)}
    assert not found, found


def _visible_html_text(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.DOTALL)
    attrs = " ".join(re.findall(r'(?:title|alt|aria-label|content)="([^"]*)"', html))
    return re.sub(r"<[^>]+>", " ", html) + " " + attrs


def test_no_banned_word_in_the_html_or_manifest():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    manifest = json.loads((STATIC / "manifest.json").read_text(encoding="utf-8"))
    assert find_banned(_visible_html_text(html)) == []
    assert find_banned(" ".join([manifest["name"], manifest["short_name"], manifest["description"]])) == []


def _js_string_literals(js: str) -> list[str]:
    js = re.sub(r"/\*.*?\*/", " ", js, flags=re.DOTALL)
    js = re.sub(r"(^|\s)//[^\n]*", " ", js)
    return [m.group(2) for m in re.finditer(r"""(["'`])((?:\\.|(?!\1).)*)\1""", js)]


def test_no_banned_word_in_javascript_string_literals():
    literals = _js_string_literals((STATIC / "app.js").read_text(encoding="utf-8"))
    assert len(literals) > 50  # the scanner really found the strings
    assert [s for s in literals if find_banned(s)] == []


def test_server_side_text_is_clean():
    texts = list(DEMO_NAMES.values()) + list(DEMO_NAMES) + [Settings(_env_file=None).app_display_name]
    app = create_app(Settings(_env_file=None), DemoProvider(speed=3000.0), demo=True)
    texts.append(app.title)
    with TestClient(app) as c:
        body = c.get("/api/symbols").json()
        texts += [body["name"], body["source"]] + [r["name"] for r in body["symbols"]]
        explain = c.get("/api/symbols/ARVO/explain").json()
        texts += list(explain["metrics"]) + [k for v in explain["metrics"].values() for k in v["inputs"]]
    assert [t for t in texts if find_banned(t)] == []


def test_every_calculation_input_and_metric_has_a_label_in_both_languages():
    app = create_app(Settings(_env_file=None), DemoProvider(speed=3000.0), demo=True)
    with TestClient(app) as c:
        metrics = c.get("/api/symbols/ARVO/explain").json()["metrics"]
    for lang, strings in DICT.items():
        for metric_id, e in metrics.items():
            base = "vol" if metric_id.startswith("vol_") else metric_id
            assert f"metric.{base}" in strings and f"formula.{base}" in strings, (lang, metric_id)
            for key in e["inputs"]:
                assert f"input.{key}" in strings, (lang, key)
    # the "not enough data" path shows these two as well
    assert {"input.available", "input.needed"} <= set(DICT["en"])


def test_the_demo_banner_and_disclaimer_are_present_in_both_languages():
    for lang in ("en", "he"):
        assert DICT[lang]["banner.demo"] and DICT[lang]["footer.disclaimer"]
    assert "DEMO DATA" in DICT["en"]["banner.demo"]
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'data-i18n="banner.demo"' in html and 'data-i18n="footer.disclaimer"' in html


def test_the_chart_attribution_logo_stays_on():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "attributionLogo: true" in js
    assert "attributionLogo: false" not in js
