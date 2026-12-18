"""Bugs found in the code review of the ticker ID card (2026-12-15), one test per bug.

Names marked "real wording" are the naming style found in the real lists that day.
"""
import threading
from datetime import date
from pathlib import Path

import pytest
import refdata_fixtures as fx
from fastapi.testclient import TestClient
from test_card_api import FakeSource, make_app
from test_check_bundle import check_bundle
from test_refdata_fetch import FakeNet, loader

from rulemark import app as app_module
from rulemark.refcard import build_card, classify_asset, detect_leverage
from rulemark.refdata import (
    ParsedList,
    RefIndex,
    SecEntry,
    Security,
    parse_nasdaqlisted,
    parse_otherlisted,
)
from rulemark.refdata_fetch import RefDataLoader, RefDataUnavailable


def stock(symbol, name, cik=None):
    return Security(symbol, name, "NYSE", False, False, cik)


def index_of(*securities, sec=None):
    return RefIndex.build(nasdaq=ParsedList(list(securities), None), sec=sec)


# ---------- downloads ----------

def test_when_nothing_could_be_loaded_the_next_lookup_tries_again(tmp_path):
    net = FakeNet(fail={"nasdaqlisted.txt", "otherlisted.txt", "company_tickers.json"})
    ld, _ = loader(tmp_path, net)
    with pytest.raises(RefDataUnavailable):
        ld.get()
    net.fail = set()  # the Wi-Fi is back
    index, notes = ld.get()
    assert index.get("AAPL") is not None and notes == []


def test_a_missing_list_is_retried_after_a_short_wait_not_tomorrow(tmp_path):
    net = FakeNet(fail={"nasdaqlisted.txt"})
    now = {"t": 1000.0}
    ld = RefDataLoader(tmp_path / "c", None, fetch=net, today=lambda: date(2026, 12, 15),
                       clock=lambda: now["t"])
    index, notes = ld.get()
    assert index.get("AAPL") is None and "download_failed" in notes
    net.fail = set()
    calls = len(net.calls)
    ld.get()  # straight away: no hammering
    assert len(net.calls) == calls
    now["t"] += 61
    index, notes = ld.get()
    assert index.get("AAPL") is not None and "download_failed" not in notes
    assert [n for n, _ in net.calls[calls:]] == ["nasdaqlisted.txt"]  # only the missing one


@pytest.mark.parametrize("ua", ["רועי roy@example.invalid", "Test\nPerson t@example.invalid"])
def test_a_user_agent_that_cannot_be_sent_is_a_note_not_a_crash(tmp_path, ua):
    net = FakeNet()
    ld, _ = loader(tmp_path, net, ua=ua)
    index, notes = ld.get()
    assert notes == ["sec_skipped_bad_user_agent"] and index.get("AAPL") is not None
    assert "company_tickers.json" not in [n for n, _ in net.calls]


# ---------- merging the two sources ----------

@pytest.mark.parametrize("nasdaq_symbol, sec_symbol", [
    ("BAC$L", "BAC.PL"), ("AAC.U", "AAC.UN"), ("AAC.W", "AAC.WT"), ("AIIA.R", "AIIA.RI"),
])
def test_suffix_styles_of_the_two_sources_become_one_security(nasdaq_symbol, sec_symbol):
    idx = index_of(stock(nasdaq_symbol, "Example Co Security"), sec=[SecEntry(7, sec_symbol, "EXAMPLE CO")])
    assert [s.symbol for s in idx.securities] == [nasdaq_symbol] and idx.get(nasdaq_symbol).cik == 7
    card = build_card(idx, sec_symbol.replace(".", "-"))  # typed the SEC way: same card
    assert card["found"] and card["symbol"] == nasdaq_symbol and card["exchange"] == "NYSE"


def test_a_suffix_with_no_partner_stays_its_own_row():
    idx = index_of(stock("KEY", "KeyCorp Common Stock"), sec=[SecEntry(9, "KEY.PI", "KEYCORP")])
    assert idx.get("KEY.PI").cik == 9 and idx.get("KEY.PI").exchange is None


# ---------- same company ----------

@pytest.mark.parametrize("a, b", [
    ("American Express Company Common Stock", "Express, Inc. Common Stock"),
    ("Capital Bancorp, Inc. - Common Stock", "The Bancorp, Inc. - Common Stock"),
    ("First American Corporation (New) Common Stock", "First Capital, Inc. - Common Stock"),
    ("Toro Corp. - Common Shares", "Toro Company (The) Common Stock"),
])
def test_different_companies_are_not_called_the_same_company(a, b):
    assert build_card(index_of(stock("AAA", a), stock("ZZZ", b)), "AAA")["same_company"] == []


@pytest.mark.parametrize("a, b", [
    ("Berkshire Hathaway Inc. Common Stock", "Berkshire Hathaway Inc. New Common Stock"),
    ("Alphabet Inc. - Class C Capital Stock", "Alphabet Inc. - Class A Common Stock"),
    ("Example Holdings Ltd. Class A Ordinary Shares", "Example Holdings Ltd. Warrants"),
])
def test_share_classes_of_one_company_are_still_linked(a, b):
    same = build_card(index_of(stock("AAA", a), stock("ZZZ", b)), "AAA")["same_company"]
    assert [s["symbol"] for s in same] == ["ZZZ"]


# ---------- asset type ----------

@pytest.mark.parametrize("name, expected", [
    ("Preferred Bank - Common Stock", "stock"),
    ("Example Dynamic Preferred and Income Fund Inc. Common Stock", "stock"),
    ("Unit Corporation Common Stock", "stock"),
    ("Example Corp Common Stock Purchase Warrant", "other"),
    ("Example Inc. Warrants, each whole warrant exercisable for one share of Common Stock", "other"),
    ("Example Corp. Units, each consisting of one share of Class A Common Stock", "other"),
    ("Example Corp - Rights that convert into Class A Common Stock", "other"),
    ("Example Bank 5.00% Series B Preferred Stock", "other"),
    # real wording: the lists shorten these words, and "$" in a symbol marks a preferred series
    ("Example Bank Corporation Non Cumulative Perpetual Conv Pfd Ser L", "other"),
    ("Example Insurance Ltd 5.625% Perpetual Non-Cumulative Preference Shares", "other"),
    ("Example Power, LLC First Mortgage Bonds, 4.875% Series Due September 1, 2066", "other"),
    ("Example Edge Acquisition Corporation Rights to receive one-fourth of one share of Common Stock", "other"),
    ("Example Telecom Ltd American Depositary Shares", "stock"),
    ("Example Municipal Bond Fund, Inc. Common Stock", "stock"),
    ("RTX Corporation Common Stock", "stock"),
])
def test_a_company_called_preferred_or_unit_is_still_a_stock(name, expected):
    assert classify_asset(name, False)[0] == expected


def test_a_dollar_sign_in_the_symbol_marks_a_preferred_series_or_note():
    card = build_card(index_of(stock("EQH$A", "Example Holdings, Inc. Depositary Shares")), "EQH$A")
    assert card["asset_type"] == {"type": "other", "basis": "symbol_suffix", "matched": "$"}


# ---------- leverage ----------

@pytest.mark.parametrize("name, multiple", [
    ("UltraPro Short Dow30", -3), ("UltraPro MidCap400", 3),  # real wording: no "ProShares"
    ("MicroSectors -3? Short Example ETNs", -3),  # real wording: the list has "?" for a multiply sign
    ("MicroSectors 3? Long Example ETNs", 3),
])
def test_leveraged_names_without_the_usual_wording(name, multiple):
    assert detect_leverage(name, True)["multiple"] == multiple


@pytest.mark.parametrize("name", [
    "AXS Short Innovation Daily ETF", "Example Ultra Short Income ETF", "Angel Oak UltraShort Income ETF",
    "Example Long/Short Equity ETF", "Example Short Muni ETF",
])
def test_a_bare_short_is_reported_as_unclear_never_as_inverse(name):
    lev = detect_leverage(name, True)
    assert lev["unclear"] is True and not lev["inverse"] and not lev["leveraged"]
    assert "short" in lev["matched"].lower()


@pytest.mark.parametrize("name", ["Vanguard Short-Term Treasury ETF", "Example Short Duration ETF"])
def test_short_dated_bond_wording_is_not_unclear(name):
    assert detect_leverage(name, True) is None


def test_a_row_with_no_fund_flag_says_it_was_not_checked():
    idx = index_of(stock("AAA", "Example Common Stock"), sec=[SecEntry(3, "OTCX", "EXAMPLE SHORT FUND")])
    assert build_card(idx, "OTCX")["leverage_checked"] is False
    assert build_card(idx, "AAA")["leverage_checked"] is True


# ---------- server ----------

def test_the_card_is_built_off_the_event_loop(monkeypatch):
    """Scanning ~16,000 names on the event loop would pause the live prices."""
    seen = {}

    def spy(*args):
        seen["card"] = threading.current_thread().name
        return build_card(*args)

    monkeypatch.setattr(app_module, "build_card", spy)
    app = make_app(refdata=FakeSource())

    @app.middleware("http")
    async def note_loop(request, call_next):
        seen["loop"] = threading.current_thread().name
        return await call_next(request)

    with TestClient(app) as client:
        assert client.get("/api/ticker/VHT/card").status_code == 200
    assert seen["card"] != seen["loop"]


def test_a_slash_in_the_ticker_is_sent_as_a_dot():
    js = (Path(app_module.__file__).parent / "static" / "card.js").read_text(encoding="utf-8")
    assert 'raw.trim().replaceAll("/", ".")' in js


# ---------- release leak check ----------

@pytest.mark.parametrize("line", [
    "SEC_USER_AGENT=Roy X roy@example.invalid", 'SEC_USER_AGENT="Jane Doe jane@example.invalid"',
    "SEC_USER_AGENT = 'Al B al@example.invalid'", 'ALPACA_API_SECRET="abcdefgh12345678"',
])
def test_short_names_and_quoted_values_are_caught(line):
    assert check_bundle.ASSIGNMENT.search(line.encode())


@pytest.mark.parametrize("text", [
    "SEC_USER_AGENT=\nALPACA_API_KEY=\n", 'SEC_USER_AGENT=""', "SEC_USER_AGENT is not set in .env",
    "SEC_USER_AGENT == x",
])
def test_empty_placeholders_are_fine(text):
    assert not check_bundle.ASSIGNMENT.search(text.encode())


def test_the_fixture_files_still_parse():  # guards the helpers above
    assert parse_nasdaqlisted(fx.NASDAQ).securities and parse_otherlisted(fx.OTHER).securities
