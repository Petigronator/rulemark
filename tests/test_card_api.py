"""/api/ticker/{symbol}/card: demo mode uses only the fictional file, personal mode the real lists."""
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
import refdata_fixtures as fx
from fastapi.testclient import TestClient

from rulemark import refdata_fetch
from rulemark.app import create_app
from rulemark.config import Settings
from rulemark.demo import DemoProvider
from rulemark.refdata import (
    RefIndex,
    parse_nasdaqlisted,
    parse_otherlisted,
    parse_sec_tickers,
)
from rulemark.refdata_fetch import RefDataUnavailable


def make_app(**kwargs):
    provider = DemoProvider(seed=7, speed=3000.0, warmup_minutes=20)
    return create_app(Settings(_env_file=None), provider, **kwargs)


class FakeSource:
    def __init__(self, notes=(), error=None):
        self.index = RefIndex.build(
            nasdaq=parse_nasdaqlisted(fx.NASDAQ), other=parse_otherlisted(fx.OTHER),
            sec=parse_sec_tickers(fx.SEC), sec_as_of=date(2026, 12, 14))
        self.notes, self.error, self.calls = list(notes), error, 0

    def get(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.index, self.notes


def test_demo_card_comes_from_the_fictional_file():
    with TestClient(make_app(demo=True)) as c:
        r = c.get("/api/ticker/arvo/card")
        assert r.status_code == 200
        card = r.json()
        assert card["symbol"] == "ARVO" and card["found"] and card["demo"] is True
        assert card["name"].endswith("(fictional)")
        assert card["sources"] == [{"id": "demo_reference", "as_of": "2026-01-05"}]
        assert [h["symbol"] for h in card["similar"]] == ["ARVU"]
        # a real ticker is simply unknown in the demo: no real data behind it
        tqqq = c.get("/api/ticker/TQQQ/card").json()
        assert tqqq["found"] is False and tqqq["name"] is None


def test_demo_mode_never_builds_the_real_downloader(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the demo must not create the real reference loader")
    monkeypatch.setattr(refdata_fetch, "RefDataLoader", boom)
    with TestClient(make_app(demo=True)) as c:
        assert c.get("/api/ticker/KHT/card").status_code == 200


def test_the_demo_runs_without_the_downloader_and_its_web_client():
    """The public build excludes these modules (packaging/rulemark.spec), so nothing may need them."""
    code = ("import sys\nfor m in ('rulemark.refdata_fetch', 'httpx', 'httpcore', 'certifi'): sys.modules[m] = None\n"
            "import rulemark.desktop\nfrom rulemark.app import create_app\nfrom rulemark.config import Settings\n"
            "create_app(Settings(_env_file=None), demo=True)\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr[-800:]
    spec = (Path(__file__).parent.parent / "packaging" / "rulemark.spec").read_text(encoding="utf-8")
    assert '"rulemark.refdata_fetch", "httpx", "httpcore", "certifi"' in spec


def test_unknown_symbol_still_returns_a_card_with_similar_tickers():
    with TestClient(make_app(demo=True)) as c:
        card = c.get("/api/ticker/FJORD/card").json()
        assert card["found"] is False and [h["symbol"] for h in card["similar"]] == ["FJRD"]


@pytest.mark.parametrize("bad", ["A%20B", "%3Cscript%3E", "WAYTOOLONGSYMBOL1"])
def test_garbage_is_a_422_not_a_crash(bad):
    with TestClient(make_app(demo=True)) as c:
        assert c.get(f"/api/ticker/{bad}/card").status_code == 422


def test_personal_mode_uses_the_injected_source_and_passes_its_notes_on():
    source = FakeSource(notes=["sec_skipped_no_user_agent"])
    with TestClient(make_app(demo=False, refdata=source)) as c:
        card = c.get("/api/ticker/vht/card").json()
        assert card["demo"] is False and card["name"] == "Vanguard Health Care ETF"
        assert card["notes"] == ["sec_skipped_no_user_agent"]
        assert "VGT" in [h["symbol"] for h in card["similar"]]
        c.get("/api/ticker/ZM/card")
    assert source.calls == 2


def test_missing_reference_data_is_a_503_with_a_plain_message():
    with TestClient(make_app(demo=False, refdata=FakeSource(error=RefDataUnavailable("x")))) as c:
        r = c.get("/api/ticker/ZM/card")
        assert r.status_code == 503 and "reference" in r.json()["detail"]


def test_the_card_route_does_not_shadow_the_static_files():
    with TestClient(make_app(demo=True)) as c:
        assert c.get("/").status_code == 200
        assert c.get("/api/symbols").status_code == 200
