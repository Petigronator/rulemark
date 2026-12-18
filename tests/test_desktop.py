"""Desktop launcher logic, tested without opening a window.

The window itself (pywebview) is checked by hand on the built exe; everything the
launcher decides (free port, server thread, clean stop, single instance, missing
WebView2, logging without a console) is plain code and is tested here.
"""
import logging
import subprocess
import sys
import time
import urllib.request
import uuid

import httpx
import pytest

from rulemark import desktop

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only API")


@pytest.fixture
def server():
    srv = desktop.start_server(desktop.build_demo_app())
    yield srv
    desktop.stop_server(srv)


# ---------- demo lock ----------

def test_desktop_app_is_demo_only_and_ignores_env_file(tmp_path, monkeypatch):
    """A .env next to the exe must not be able to switch on real data or secrets."""
    (tmp_path / ".env").write_text("ALPACA_API_KEY=should-never-be-read\nDEMO_SEED=999\n")
    monkeypatch.chdir(tmp_path)
    from rulemark.config import get_settings
    get_settings.cache_clear()
    app = desktop.build_demo_app()
    hub = app.state.hub
    assert hub.demo is True
    assert hub.provider.name == "demo-simulated"
    assert desktop.load_settings().alpaca_api_key is None
    assert desktop.load_settings().demo_seed == 7  # the default, not the .env's 999
    get_settings.cache_clear()


# ---------- server thread ----------

def test_start_server_picks_a_free_port_and_serves(server):
    assert server.port not in (0, 8000)  # 8000 belongs to the browser demo
    assert server.url == f"http://127.0.0.1:{server.port}"
    assert httpx.get(server.url + "/").status_code == 200
    body = httpx.get(server.url + "/api/symbols").json()
    assert body["demo"] is True and len(body["symbols"]) == 7


def test_two_servers_get_two_different_ports():
    a = desktop.start_server(desktop.build_demo_app())
    b = desktop.start_server(desktop.build_demo_app())
    try:
        assert a.port != b.port
    finally:
        desktop.stop_server(a)
        desktop.stop_server(b)


def test_stop_server_is_fast_and_ends_the_thread():
    srv = desktop.start_server(desktop.build_demo_app())
    t0 = time.monotonic()
    desktop.stop_server(srv)
    assert time.monotonic() - t0 < 5
    assert not srv.thread.is_alive()
    with pytest.raises(httpx.TransportError):
        httpx.get(srv.url + "/", timeout=1)  # the port is really released


def test_stop_server_with_an_open_websocket_still_finishes_in_time():
    from websockets.sync.client import connect
    srv = desktop.start_server(desktop.build_demo_app())
    with connect(srv.url.replace("http", "ws") + "/ws") as ws:
        assert '"snapshot"' in ws.recv(timeout=5)
        t0 = time.monotonic()
        desktop.stop_server(srv)
        assert time.monotonic() - t0 < 5
    assert not srv.thread.is_alive()


def test_start_server_reports_a_server_that_never_starts():
    async def failing_lifespan_app(scope, receive, send):
        if scope["type"] == "lifespan":
            await receive()
            await send({"type": "lifespan.startup.failed", "message": "boom"})
            return

    with pytest.raises(desktop.ServerStartError):
        desktop.start_server(failing_lifespan_app, timeout=5)


def test_importing_desktop_does_not_import_webview():
    """Ubuntu CI has no pywebview; the import must stay lazy (CTO plan 4a)."""
    out = subprocess.run(
        [sys.executable, "-c",
         "import sys, rulemark.desktop; print('webview' in sys.modules)"],
        capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip() == "False"


# ---------- single instance ----------

@windows_only
def test_second_instance_is_refused_until_the_first_is_released():
    name = f"Local\\Rulemark.Test.{uuid.uuid4().hex}"
    first = desktop.acquire_single_instance(name)
    assert first is not None
    assert desktop.acquire_single_instance(name) is None
    first.release()
    again = desktop.acquire_single_instance(name)
    assert again is not None  # a closed first window frees the slot
    again.release()


# ---------- WebView2 ----------

def test_webview2_missing_when_no_registry_key_has_a_version():
    assert desktop.webview2_installed(reader=lambda hive, path: None) is False
    assert desktop.webview2_installed(reader=lambda hive, path: "0.0.0.0") is False
    assert desktop.webview2_installed(reader=lambda hive, path: "") is False


def test_webview2_found_when_any_key_has_a_version():
    seen = []

    def reader(hive, path):
        seen.append((hive, path))
        return "131.0.2903.112" if len(seen) == 2 else None

    assert desktop.webview2_installed(reader=reader) is True
    assert len(seen) == 2  # stops at the first hit


def test_webview2_message_has_microsoft_download_link():
    text = desktop.WEBVIEW2_MISSING_MESSAGE
    assert "https://developer.microsoft.com/microsoft-edge/webview2" in text
    assert "WebView2" in text


@windows_only
def test_webview2_present_on_this_machine():
    assert desktop.webview2_installed() is True


# ---------- logging without a console ----------

def test_windowed_build_has_no_stdout_and_logging_still_works(tmp_path, monkeypatch):
    """PyInstaller's console=False sets sys.stdout/stderr to None."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    logfile = desktop.setup_logging()
    try:
        logging.getLogger("rulemark.test").warning("hello from a windowed app")
        print("print() must not crash either")
        for h in logging.getLogger().handlers:
            h.flush()
        assert logfile == tmp_path / "Rulemark" / "logs" / "desktop.log"
        assert "hello from a windowed app" in logfile.read_text(encoding="utf-8")
        assert sys.stdout is not None and sys.stderr is not None
    finally:
        desktop._reset_logging_for_tests()


# ---------- the log file never says which tickers were viewed ----------

@pytest.fixture
def own_log_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    yield tmp_path / "Rulemark" / "logs"
    desktop._reset_logging_for_tests()


def test_opening_a_chart_leaves_no_ticker_in_the_log_file(own_log_folder):
    logfile = desktop.setup_logging()
    running = desktop.start_server(desktop.build_demo_app())
    try:
        # not httpx: it logs its own requests, and would put the ticker in the file itself
        with urllib.request.urlopen(running.url + "/api/symbols/BLTX/history") as response:
            assert response.status == 200
    finally:
        desktop.stop_server(running)
    text = logfile.read_text(encoding="utf-8")
    assert "server listening" in text  # the log itself still works
    assert "BLTX" not in text


def test_start_removes_viewed_tickers_that_older_versions_logged(own_log_folder):
    kept_before = "2026-12-15 10:00:00,000 INFO rulemark.desktop: Rulemark desktop 0.2.0 starting\n"
    viewed = ('2026-12-15 10:00:05,000 INFO uvicorn.access: 127.0.0.1:5000 - '
              '"GET /api/symbols/BLTX/history HTTP/1.1" 200\n')
    kept_after = "2026-12-15 10:01:00,000 WARNING rulemark.desktop: server did not stop within 5 s\n"
    own_log_folder.mkdir(parents=True)
    (own_log_folder / "desktop.log").write_text(kept_before + viewed + kept_after, encoding="utf-8")

    logfile = desktop.setup_logging()

    assert logfile.read_text(encoding="utf-8") == kept_before + kept_after


def test_version_is_single_sourced():
    import rulemark
    assert rulemark.__version__ == "0.3.0"
    assert rulemark.__version__ in desktop.window_title()
    assert "synthetic" in desktop.window_title().lower()


# ---------- window size: fit the screen's work area, DPI-aware, centred ----------
# pywebview takes width/height/x/y in LOGICAL pixels and multiplies by the DPI scale. A
# 1280x800 window on a 1920x1080 screen at 150% needs 1920x1200 physical pixels: too big.

def physical_size(g, scale):
    return g.width * scale, g.height * scale


@pytest.mark.parametrize("work, scale, expected", [
    # work area in PHYSICAL pixels (screen minus taskbar), DPI scale, expected logical window
    ((1280, 680), 1.0, (1264, 664)),     # 1280x720 screen, 40 px taskbar: shrinks to fit
    ((1366, 728), 1.0, (1280, 712)),     # 1366x768: width fits, height shrinks
    ((1920, 1040), 1.0, (1280, 800)),    # 1920x1080: the normal size, nothing to fix
    ((1920, 1040), 1.5, (1264, 677)),    # Roy's screen: 1920x1080 at 150% = 1280x720 logical
    ((1920, 1040), 1.25, (1280, 800)),   # 150% is the problem; 125% still fits
])
def test_window_fits_the_work_area_and_is_centred(work, scale, expected):
    g = desktop.fit_window(work_area=(0, 0, *work), scale=scale)
    assert (g.width, g.height) == expected
    # it fits inside the work area in PHYSICAL pixels, which is what the old 1280x800 did not
    pw, ph = physical_size(g, scale)
    assert pw <= work[0] and ph <= work[1]
    # centred: equal space left and right, and above and below (within one pixel of rounding)
    assert abs(g.x * scale * 2 + pw - work[0]) <= 2 * scale and abs(g.y * scale * 2 + ph - work[1]) <= 2 * scale


def test_the_old_fixed_size_overflowed_on_roys_screen():
    """Wrong way next to right way: 1280x800 logical at 150% on a 1920x1040 work area."""
    assert (1280 * 1.5, 800 * 1.5) == (1920.0, 1200.0)  # wrong way: 160 px taller than the work area
    g = desktop.fit_window(work_area=(0, 0, 1920, 1040), scale=1.5)
    assert g.height * 1.5 <= 1040  # right way


def test_a_work_area_that_does_not_start_at_zero_moves_the_window_with_it():
    """Taskbar on the left or top: the work area starts at (80, 0) physical."""
    g = desktop.fit_window(work_area=(80, 0, 1920, 1080), scale=1.0)
    assert g.x >= 80 and g.x + g.width <= 1920


def test_minimum_size_never_exceeds_the_window():
    g = desktop.fit_window(work_area=(0, 0, 800, 500), scale=1.0)
    assert g.min_size[0] <= g.width and g.min_size[1] <= g.height and g.width <= 800 and g.height <= 500


def test_without_screen_info_the_old_default_is_used():
    g = desktop.default_window()
    assert (g.width, g.height, g.x, g.y) == (1280, 800, None, None)
    assert desktop.query_work_area() is None or len(desktop.query_work_area()) == 2


@windows_only
def test_the_real_screen_query_returns_sane_numbers():
    area, scale = desktop.query_work_area()
    left, top, right, bottom = area
    assert right - left >= 640 and bottom - top >= 480 and 1.0 <= scale <= 5.0


# ---------- the viewing log: kept from source, never in the download ----------

def test_the_download_keeps_the_viewing_log_in_memory_only(own_log_folder, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert desktop.viewing_log_file() is None


def test_run_from_source_the_viewing_log_is_a_file_next_to_the_levels(own_log_folder):
    assert desktop.viewing_log_file() == own_log_folder.parent / "viewing-log.sqlite"


@pytest.mark.parametrize("with_file,edition", [(False, "public"), (True, "personal")])
def test_the_window_shows_the_right_edition(tmp_path, with_file, edition):
    log_file = tmp_path / "viewing-log.sqlite" if with_file else None
    running = desktop.start_server(desktop.build_demo_app(tmp_path / "rulemark.sqlite", log_file))
    try:
        httpx.put(running.url + "/api/log/recording", json={"on": True})
        httpx.post(running.url + "/api/log/check", json={"symbol": "EMBR", "kind": "select"})
        assert httpx.get(running.url + "/api/log").json()["edition"] == edition
    finally:
        desktop.stop_server(running)
    found = [f.name for f in tmp_path.iterdir() if b"EMBR" in f.read_bytes()]
    assert found == (["viewing-log.sqlite"] if with_file else [])
