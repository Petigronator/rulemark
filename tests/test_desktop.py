"""Desktop launcher logic, tested without opening a window.

The window itself (pywebview) is checked by hand on the built exe; everything the
launcher decides (free port, server thread, clean stop, single instance, missing
WebView2, logging without a console) is plain code and is tested here.
"""
import logging
import subprocess
import sys
import time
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


def test_version_is_single_sourced():
    import rulemark
    assert rulemark.__version__ == "0.1.0"
    assert rulemark.__version__ in desktop.window_title()
    assert "synthetic" in desktop.window_title().lower()
