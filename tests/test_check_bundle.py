"""The release leak check (lesson 8): a bad bundle must fail, a good one must pass."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "check_bundle.py"
spec = importlib.util.spec_from_file_location("check_bundle", SCRIPT)
check_bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_bundle)

FAKE_TOKEN = "123456789:" + "A" * 35  # shaped like a Telegram bot token, but invented


@pytest.fixture
def good(tmp_path):
    """The smallest bundle that looks like the real one."""
    root = tmp_path / "Rulemark"
    (root / "_internal" / "rulemark" / "static").mkdir(parents=True)
    (root / "Rulemark.exe").write_bytes(b"MZ not a real exe")
    (root / "THIRD_PARTY_LICENSES.txt").write_text("licences", encoding="utf-8")
    (root / "_internal" / "rulemark" / "static" / "index.html").write_text("<html>", encoding="utf-8")
    (root / "_internal" / "base_library.zip").write_bytes(b"PK harmless binary \x00\x01")
    static = good_static(root)
    for name in ("app.js", "style.css", "i18n.json", "manifest.json", "icon.svg", "icon-192.png"):
        (static / name).write_text("x", encoding="utf-8")
    (static / "vendor").mkdir()
    for name in ("LICENSE-lightweight-charts.txt", "NOTICE-lightweight-charts.txt", "README.md",
                 "lightweight-charts.standalone.production.js"):
        (static / "vendor" / name).write_text("x", encoding="utf-8")
    dist = root / "_internal" / "numpy-2.5.5.dist-info"
    (dist / "licenses").mkdir(parents=True)
    (dist / "METADATA").write_text("x", encoding="utf-8")
    (dist / "licenses" / "LICENSE.txt").write_text("x", encoding="utf-8")
    zone = root / "_internal" / "tzdata" / "zoneinfo"
    (zone / "Asia").mkdir(parents=True)
    (zone / "Asia" / "Jerusalem").write_bytes(b"TZif")
    (zone / "zone.tab").write_text("x", encoding="utf-8")
    (root / "_internal" / "pandas.pyd").write_bytes(b"MZ")
    return root


def good_static(root):
    return root / "_internal" / "rulemark" / "static"


def test_good_bundle_passes(good):
    assert check_bundle.scan(good) == []


@pytest.mark.parametrize("name", [".env", ".env.local", "settings.env"])
def test_env_files_fail(good, name):
    (good / "_internal" / name).write_text("APP_PORT=1\n", encoding="utf-8")
    problems = check_bundle.scan(good)
    assert problems and any(name in p for p in problems)


@pytest.mark.parametrize("name", ["rulemark.sqlite", "viewing-log.sqlite", "cache.db", "prices.csv", "x.parquet"])
def test_data_files_fail(good, name):
    (good / "_internal" / name).write_bytes(b"data")
    assert check_bundle.scan(good)


@pytest.mark.parametrize("folder", ["tests", "fixtures", "yfinance", "telegram", "curl_cffi"])
def test_forbidden_folders_fail(good, folder):
    (good / "_internal" / folder).mkdir()
    (good / "_internal" / folder / "x.txt").write_text("x", encoding="utf-8")
    assert any(folder in p for p in check_bundle.scan(good))


def test_secret_assignment_fails_and_is_not_echoed(good):
    (good_static(good) / "app.js").write_text("ALPACA_API_KEY=PKABCDEF123456\n", encoding="utf-8")
    problems = check_bundle.scan(good)
    assert any("secret assignment" in p for p in problems)
    assert "PKABCDEF123456" not in " ".join(problems)  # the report itself must not leak


def test_empty_placeholder_is_not_a_secret(good):
    (good_static(good) / "app.js").write_text("ALPACA_API_KEY=\n", encoding="utf-8")
    assert check_bundle.scan(good) == []


def test_telegram_token_shape_fails_even_inside_a_binary(good):
    (good / "_internal" / "blob.pyd").write_bytes(b"\x00\x01" + FAKE_TOKEN.encode() + b"\x02")
    assert any("Telegram" in p for p in check_bundle.scan(good))


def test_real_value_from_local_env_file_is_found_anywhere(good, tmp_path):
    env = tmp_path / ".env"
    env.write_text("FINNHUB_API_KEY=c0ffee-not-a-real-key-123\nAPP_PORT=8000\n", encoding="utf-8")
    (good_static(good) / "app.js").write_bytes(b"..c0ffee-not-a-real-key-123..")
    problems = check_bundle.scan(good, env_file=env)
    assert any("local .env" in p for p in problems) and "c0ffee" not in " ".join(problems)


def test_missing_required_files_fail(good):
    (good / "THIRD_PARTY_LICENSES.txt").unlink()
    assert any("THIRD_PARTY_LICENSES" in p for p in check_bundle.scan(good))
    (good / "Rulemark.exe").unlink()
    assert any("Rulemark.exe" in p for p in check_bundle.scan(good))


def test_main_exit_codes(good, tmp_path, capsys):
    assert check_bundle.main([str(good), "--no-env-file"]) == 0
    (good / ".env").write_text("X=1", encoding="utf-8")
    assert check_bundle.main([str(good), "--no-env-file"]) == 1
    assert "FAIL" in capsys.readouterr().out


# ---------- allowlist: anything not explicitly allowed fails ----------

@pytest.mark.parametrize("where", [
    "_internal/nasdaqlisted.txt",
    "nasdaqlisted.txt",
    "_internal/rulemark/nasdaqlisted.txt",
    "_internal/rulemark/static/nasdaqlisted.txt",
    "_internal/rulemark/static/vendor/nasdaqlisted.txt",
    "_internal/rulemark/static/company_tickers.json",
    "_internal/company_tickers.json",
    "_internal/tzdata/zoneinfo/nasdaqlisted.txt",
    "_internal/numpy-2.5.5.dist-info/nasdaqlisted.txt",
    "_internal/mystery.bin",
    "_internal/rulemark/static/extra.dat",
])
def test_unlisted_files_fail_the_allowlist(good, where):
    """Reference data such as a ticker list has no secret in it, so only an allowlist stops it."""
    target = good / where
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("AAPL|Apple Inc.\nMSFT|Microsoft\n", encoding="utf-8")
    problems = check_bundle.scan(good)
    assert any(where in p and "not on the allowlist" in p for p in problems)


def test_planted_env_still_fails_and_normal_files_still_pass(good):
    assert check_bundle.scan(good) == []
    (good / "_internal" / ".env").write_text("APP_PORT=1\n", encoding="utf-8")
    assert any(".env" in p for p in check_bundle.scan(good))


# ---------- W7: real reference lists must never ship (decisions.md #17) ----------

REAL_NASDAQ = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\nAAPL|Apple Inc.|Q|N|N|100|N|N\n"
REAL_OTHER = "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n"
REAL_SEC = '{"0":{"cik_str":320193,"ticker":"AAPL","title":"Apple Inc."}}'


@pytest.mark.parametrize("where", [
    "_internal/nasdaqlisted.txt", "_internal/otherlisted.txt", "_internal/company_tickers.json",
    "_internal/company_tickers_mf.json", "_internal/rulemark/company_tickers.json",
    "_internal/rulemark/static/nasdaqlisted.txt", "_internal/refdata/anything.dat",
])
def test_planted_reference_files_fail(good, where):
    target = good / where
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(REAL_SEC if where.endswith(".json") else REAL_NASDAQ, encoding="utf-8")
    problems = check_bundle.scan(good)
    assert any(where in p for p in problems), problems


@pytest.mark.parametrize("content", [REAL_NASDAQ, REAL_OTHER, REAL_SEC])
def test_reference_data_renamed_to_an_allowed_name_is_still_found_by_content(good, content):
    """The allowlist alone would pass a real list saved as app.js: the content is checked too."""
    (good_static(good) / "app.js").write_text(content, encoding="utf-8")
    problems = check_bundle.scan(good)
    assert any("reference list content" in p and "app.js" in p for p in problems), problems


def test_the_sec_user_agent_assignment_is_a_secret(good):
    (good_static(good) / "app.js").write_text("SEC_USER_AGENT=Jane Doe jane@example.invalid\n", encoding="utf-8")
    problems = check_bundle.scan(good)
    assert any("secret assignment" in p for p in problems) and "jane@" not in " ".join(problems)


def test_the_sec_user_agent_value_from_the_local_env_is_found_anywhere(good, tmp_path):
    env = tmp_path / ".env"
    env.write_text("SEC_USER_AGENT=Jane Doe jane@example.invalid\n", encoding="utf-8")
    (good_static(good) / "app.js").write_bytes(b"x Jane Doe jane@example.invalid x")
    assert any("local .env" in p for p in check_bundle.scan(good, env_file=env))


def test_the_signatures_match_the_file_formats_we_parse():
    """demo_refdata.py is compiled into the exe, not shipped as a file; if it ever were shipped
    as text, the check would say so. The signatures must match the formats the parsers read."""
    from rulemark import demo_refdata
    assert any(sig in demo_refdata.NASDAQ_LISTED.encode() for sig in check_bundle.REFERENCE_SIGNATURES)


@pytest.mark.parametrize("name", ["api-ms-win-core-file-l1-1-0.dll", "ucrtbase.dll"])
def test_windows_system_libraries_copied_from_another_program_are_caught(good, name):
    """On 2026-12-15 PyInstaller copied 41 of these from a Java install that was on the PATH."""
    (good / "_internal" / name).write_bytes(b"MZ")
    assert any("Windows system library" in p for p in check_bundle.scan(good))
