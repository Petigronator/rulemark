"""The manual smoke script: its text output and known-case check, on fixtures (no network)."""
import importlib.util
from datetime import date
from pathlib import Path

import refdata_fixtures as fx

from rulemark.refcard import build_card
from rulemark.refdata import (
    RefIndex,
    parse_nasdaqlisted,
    parse_otherlisted,
    parse_sec_tickers,
)

spec = importlib.util.spec_from_file_location(
    "refdata_smoke", Path(__file__).parent.parent / "scripts" / "refdata_smoke.py")
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

INDEX = RefIndex.build(nasdaq=parse_nasdaqlisted(fx.NASDAQ), other=parse_otherlisted(fx.OTHER),
                       sec=parse_sec_tickers(fx.SEC), sec_as_of=date(2026, 12, 14))


def test_text_output_has_the_exact_section_title_and_the_reason():
    text = smoke.format_card(build_card(INDEX, "SQQQ"))
    assert "Similar tickers (for identification only)" in text
    assert "Leveraged and inverse, -3x" in text and "UltraPro Short" in text


def test_known_cases_pass_on_the_fixtures_and_fail_when_the_data_is_wrong():
    cards = {s: build_card(INDEX, s) for s in ("VHT", "ZM", "ZOOM", "TQQQ", "SQQQ")}
    assert smoke.check_known_cases(cards) == []
    cards["TQQQ"]["leverage"] = None  # pretend the rule stopped working
    assert smoke.check_known_cases(cards) == ["TQQQ should be an ETF with leverage 3x"]
