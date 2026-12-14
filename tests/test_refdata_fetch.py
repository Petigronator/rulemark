"""Personal mode: download the reference files at most once a day into a local cache."""
import logging
from datetime import date
from pathlib import Path

import pytest
import refdata_fixtures as fx

from rulemark import refdata_fetch
from rulemark.refdata_fetch import RefDataLoader, RefDataUnavailable, default_cache_dir

UA = "Test Person test.person@example.invalid"  # invented; stands in for Roy's name and email
BODIES = {
    "nasdaqlisted.txt": fx.NASDAQ, "otherlisted.txt": fx.OTHER, "company_tickers.json": fx.SEC,
}


class FakeNet:
    """Records every request instead of touching the network."""

    def __init__(self, bodies=None, fail=()):
        self.bodies = dict(BODIES if bodies is None else bodies)
        self.fail = set(fail)
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url: str, headers: dict) -> bytes:
        name = url.rsplit("/", 1)[-1]
        self.calls.append((name, dict(headers)))
        if name in self.fail:
            raise OSError("network down")
        return self.bodies[name].encode()


def loader(tmp_path, net, *, ua=UA, today=date(2026, 12, 14)):
    clock = {"today": today}
    ld = RefDataLoader(tmp_path / "cache", ua, fetch=net, today=lambda: clock["today"])
    return ld, clock


def test_first_call_downloads_everything_and_builds_the_index(tmp_path):
    net = FakeNet()
    ld, _ = loader(tmp_path, net)
    index, notes = ld.get()
    assert sorted(n for n, _ in net.calls) == sorted(BODIES) and notes == []
    assert index.get("ZM").cik == 1585521 and index.get("TQQQ").is_etf is True
    assert [s["id"] for s in index.sources] == ["nasdaq_trader", "sec_company_tickers"]
    assert index.sources[1]["as_of"] == "2026-12-14"
    assert {p.name for p in (tmp_path / "cache").iterdir()} == set(BODIES) | {"downloaded_on.json"}


def test_at_most_one_download_per_day_even_across_restarts(tmp_path):
    net = FakeNet()
    ld, clock = loader(tmp_path, net)
    ld.get()
    ld.get()
    assert len(net.calls) == 3  # the second call used the memory
    ld2, _ = loader(tmp_path, net)  # a new process the same day: files on disk are fresh
    ld2.get()
    assert len(net.calls) == 3
    clock["today"] = date(2026, 12, 15)
    ld.get()  # next day: refreshed
    assert len(net.calls) == 6


def test_sec_requests_carry_the_user_agent_and_nasdaq_requests_do_not(tmp_path):
    net = FakeNet()
    loader(tmp_path, net)[0].get()
    headers = dict(net.calls)
    assert headers["company_tickers.json"]["User-Agent"] == UA
    assert UA not in headers["nasdaqlisted.txt"].values()  # the personal string goes only to the SEC


def test_without_a_user_agent_the_sec_is_skipped_with_a_clear_note(tmp_path, caplog):
    net = FakeNet()
    ld, _ = loader(tmp_path, net, ua=None)
    with caplog.at_level(logging.INFO):
        index, notes = ld.get()
    assert "company_tickers.json" not in [n for n, _ in net.calls]
    assert notes == ["sec_skipped_no_user_agent"]
    assert [s["id"] for s in index.sources] == ["nasdaq_trader"] and index.get("ZM").cik is None
    assert "SEC_USER_AGENT" in caplog.text  # the log says which setting to fill in


def test_the_user_agent_is_never_logged_or_printed(tmp_path, caplog, capsys):
    net = FakeNet(fail={"company_tickers.json"})
    ld, _ = loader(tmp_path, net)
    with caplog.at_level(logging.DEBUG):
        _, notes = ld.get()
    assert "download_failed" in notes[0]
    assert UA not in caplog.text and UA not in repr(ld) and UA not in str(notes)
    out = capsys.readouterr()
    assert UA not in out.out + out.err


def test_a_failed_download_falls_back_to_the_older_copy_and_says_so(tmp_path):
    net = FakeNet()
    ld, clock = loader(tmp_path, net)
    ld.get()
    clock["today"] = date(2026, 12, 15)
    net.fail = {"nasdaqlisted.txt"}
    index, notes = ld.get()
    assert notes == ["download_failed_used_older_copy"]
    assert index.get("TQQQ") is not None
    attempts = len(net.calls)
    ld.get()  # same day, same failure: no hammering
    assert len(net.calls) == attempts


def test_failure_with_no_copy_at_all_raises(tmp_path):
    ld, _ = loader(tmp_path, FakeNet(fail={"nasdaqlisted.txt", "otherlisted.txt"}))
    with pytest.raises(RefDataUnavailable):
        ld.get()


def test_an_error_page_does_not_replace_a_good_cache(tmp_path):
    net = FakeNet()
    ld, clock = loader(tmp_path, net)
    ld.get()
    good = (tmp_path / "cache" / "nasdaqlisted.txt").read_text(encoding="utf-8")
    clock["today"] = date(2026, 12, 15)
    net.bodies["nasdaqlisted.txt"] = "<html>Access denied</html>"
    _, notes = ld.get()
    assert notes == ["download_failed_used_older_copy"]
    assert (tmp_path / "cache" / "nasdaqlisted.txt").read_text(encoding="utf-8") == good


def test_default_cache_is_outside_the_repo_and_the_package(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    cache = default_cache_dir()
    assert cache == tmp_path / "Rulemark" / "refdata"
    repo = Path(refdata_fetch.__file__).resolve().parents[1]
    assert repo not in cache.resolve().parents


def test_the_cache_file_names_are_git_ignored():
    ignore = (Path(__file__).parent.parent / ".gitignore").read_text(encoding="utf-8")
    for name in ("nasdaqlisted*", "otherlisted*", "company_tickers*", "refdata/"):
        assert name in ignore
