"""Rulemark desktop app: the demo server inside a native window.

Entry point of the downloadable Windows build (`Rulemark.exe`); also runnable from
source with `python -m rulemark.desktop`.

PUBLIC-BUILD RULE (decision 17, lesson 8): this file can only ever show the
simulated demo market. It builds the app explicitly with `DemoProvider`, never reads
a `.env` file, and the build script fails if a secret or a real data file ends up in
the bundle. Nothing here depends on the environment to stay safe.

Plain-code parts (free port, server thread, single instance, WebView2 check, logging)
are testable without a window; only `main()` opens one.
"""
import contextlib
import ctypes
import logging
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import uvicorn

import rulemark
from rulemark.app import create_app, this_pc_only
from rulemark.config import Settings
from rulemark.demo import DemoProvider
from rulemark.kept_notes import KeptNotes
from rulemark.rules import RuleBook
from rulemark.speech import Speaker
from rulemark.viewing_log import ViewingLog

log = logging.getLogger("rulemark.desktop")

MUTEX_NAME = "Local\\Rulemark.Desktop"
ERROR_ALREADY_EXISTS = 183
START_TIMEOUT = 15.0  # seconds to wait for the server to come up
STOP_TIMEOUT = 5.0  # seconds to wait for it to shut down before giving up

WEBVIEW2_DOWNLOAD_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"
# Client GUID of the Evergreen WebView2 runtime, as documented by Microsoft.
_WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_WEBVIEW2_KEYS = (  # (hive, path): machine-wide installs first, then per-user
    ("HKLM", rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
    ("HKLM", rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
    ("HKCU", rf"Software\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
)
WEBVIEW2_MISSING_MESSAGE = (
    "Rulemark needs the Microsoft Edge WebView2 Runtime to show its window, and it "
    "was not found on this PC.\n\n"
    f"It is free from Microsoft: {WEBVIEW2_DOWNLOAD_URL}\n"
    "Install the 'Evergreen Bootstrapper', then start Rulemark again."
)


class ServerStartError(RuntimeError):
    pass


def window_title() -> str:
    return f"Rulemark {rulemark.__version__} - Demo (synthetic data)"


# ---------- logging (a windowed exe has no console) ----------

def _local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "Rulemark"


def setup_logging() -> Path:
    """Log to %LOCALAPPDATA%\\Rulemark\\logs\\desktop.log and make print() safe.

    PyInstaller's windowed mode sets sys.stdout and sys.stderr to None, which makes
    print() and some libraries crash. Both are pointed at the log file instead.
    """
    logfile = _local_appdata() / "logs" / "desktop.log"
    logfile.parent.mkdir(parents=True, exist_ok=True)
    _remove_request_lines(logfile)
    stream = open(logfile, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - lives as long as the process
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler._rulemark_desktop = True  # lets the tests find and remove it again
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    return logfile


def _remove_request_lines(logfile: Path) -> None:
    """Delete the page requests that versions up to 0.2.0 logged: they name the tickers viewed.

    The file is changed as bytes, so every other line stays exactly as it was.
    """
    if not logfile.exists():
        return
    lines = logfile.read_bytes().splitlines(keepends=True)
    kept = [line for line in lines if b" uvicorn.access: " not in line]
    if len(kept) < len(lines):
        logfile.write_bytes(b"".join(kept))


def _reset_logging_for_tests() -> None:
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_rulemark_desktop", False):
            root.removeHandler(h)
            h.close()


# ---------- the locked demo app ----------

def load_settings() -> Settings:
    """Settings from defaults only: `_env_file=None` means no .env is ever opened."""
    return Settings(_env_file=None)


def viewing_log_file() -> Path | None:
    """None in the download: there the viewing log stays in memory and is gone when the app closes."""
    is_download = getattr(sys, "frozen", False)  # set by PyInstaller
    return None if is_download else _local_appdata() / "viewing-log.sqlite"


def build_demo_app(notes_file: Path | None = None, log_file: Path | None = None):
    """notes_file keeps what the user wrote (levels, messages, rules) and the answer about recording;
    log_file keeps the viewing log. Without a file, that part is kept in memory only."""
    settings = load_settings()
    provider = DemoProvider(
        seed=settings.demo_seed, speed=settings.demo_speed, warmup_minutes=45
    )
    app = create_app(settings, provider, demo=True, rules=RuleBook(notes_file),
                     speaker=Speaker(),  # in the download it reports "not available"
                     viewing_log=ViewingLog(KeptNotes(notes_file), log_file))
    this_pc_only(app)
    return app


# ---------- server thread ----------

@dataclass
class RunningServer:
    server: uvicorn.Server
    thread: threading.Thread
    port: int

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def _run_quietly(server: uvicorn.Server, sock: socket.socket) -> None:
    # uvicorn calls sys.exit() when startup fails; in a thread that would only print
    # a traceback. start_server() notices the dead thread and reports it properly.
    try:
        server.run(sockets=[sock])
    except SystemExit:
        log.error("server startup failed")


def start_server(app, timeout: float = START_TIMEOUT) -> RunningServer:
    """Run `app` on a free loopback port in a background thread.

    The listening socket is created here and handed to uvicorn, so there is no gap
    between "found a free port" and "took it" in which another program could grab it.
    Loopback only, so Windows Firewall does not ask the user anything.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    # An app object (not an "module:app" string) means PyInstaller needs no hidden imports.
    # access_log=False: a logged request would tell which ticker was viewed, and when.
    config = uvicorn.Config(app, loop="asyncio", http="h11", ws="websockets-sansio",
                            log_config=None, access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=_run_quietly, args=(server, sock), name="rulemark-server", daemon=True
    )
    thread.start()
    deadline = time.monotonic() + timeout
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            server.should_exit = True
            thread.join(STOP_TIMEOUT)
            sock.close()
            raise ServerStartError("the local server did not start")
        time.sleep(0.02)
    log.info("server listening on 127.0.0.1:%d", port)
    return RunningServer(server, thread, port)


def stop_server(running: RunningServer, timeout: float = STOP_TIMEOUT) -> bool:
    """Ask the server to stop and wait. Returns False if it had to be abandoned."""
    running.server.should_exit = True
    running.thread.join(timeout)
    if running.thread.is_alive():
        log.warning("server did not stop within %.0f s", timeout)
        return False
    log.info("server stopped")
    return True


# ---------- single instance ----------

class InstanceLock:
    def __init__(self, handle) -> None:
        self._handle = handle

    def release(self) -> None:
        if self._handle:
            ctypes.windll.kernel32.CloseHandle(self._handle)
            self._handle = None


def acquire_single_instance(name: str = MUTEX_NAME) -> InstanceLock | None:
    """A named Windows mutex. None means another Rulemark is already running.

    Windows frees the mutex by itself when the process dies, even after a crash or
    a kill in Task Manager, so there is no stale lock file to clean up.
    """
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.CreateMutexW(None, False, name)
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS or (
        ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS
    )
    if already:
        kernel32.CloseHandle(handle)
        return None
    return InstanceLock(handle)


# ---------- WebView2 ----------

def _read_registry_pv(hive: str, path: str) -> str | None:
    import winreg
    root = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}[hive]
    try:
        with winreg.OpenKey(root, path) as key:
            return winreg.QueryValueEx(key, "pv")[0]
    except OSError:
        return None


def webview2_installed(reader=_read_registry_pv) -> bool:
    """True if the Evergreen WebView2 runtime reports a real version (Microsoft's documented check)."""
    for hive, path in _WEBVIEW2_KEYS:
        version = reader(hive, path)
        if version and version != "0.0.0.0":
            return True
    return False


# ---------- message boxes (no console, no window yet) ----------

def show_message(text: str, title: str = "Rulemark", error: bool = False) -> None:
    flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
    ctypes.windll.user32.MessageBoxW(None, text, title, flags)


# ---------- window size ----------
# pywebview takes width, height, x and y in LOGICAL pixels and multiplies them by the Windows
# display scale. So a fixed 1280x800 on a 1920x1080 screen at 150% asks for 1920x1200 real
# pixels, more than the screen: the title bar and left edge ended up off-screen (Roy, 2026-12-15).

DESIRED_SIZE = (1280, 800)
MIN_SIZE = (960, 600)
WINDOW_MARGIN = 8  # logical pixels kept free on every side of the work area


@dataclass(frozen=True)
class WindowGeometry:
    width: int
    height: int
    x: int | None  # None: let the window toolkit centre it
    y: int | None
    min_size: tuple[int, int]


def default_window() -> WindowGeometry:
    """The old fixed size, used when the screen cannot be measured."""
    return WindowGeometry(*DESIRED_SIZE, None, None, MIN_SIZE)


def fit_window(work_area: tuple[int, int, int, int], scale: float) -> WindowGeometry:
    """Window size and position (logical pixels) that fits the screen's work area, centred.

    work_area is (left, top, right, bottom) in PHYSICAL pixels, i.e. the screen without the
    taskbar. scale is the Windows display scale (1.5 = 150%). The size never grows past
    the desired 1280x800; on a smaller or heavily scaled screen it shrinks to fit.
    """
    left, top, right, bottom = (v / scale for v in work_area)  # to logical pixels
    avail_w = int(right - left) - 2 * WINDOW_MARGIN
    avail_h = int(bottom - top) - 2 * WINDOW_MARGIN
    width, height = min(DESIRED_SIZE[0], avail_w), min(DESIRED_SIZE[1], avail_h)
    x = int(left + (right - left - width) / 2)
    y = int(top + (bottom - top - height) / 2)
    return WindowGeometry(width, height, x, y, (min(MIN_SIZE[0], width), min(MIN_SIZE[1], height)))


def query_work_area() -> tuple[tuple[int, int, int, int], float] | None:
    """((left, top, right, bottom) physical pixels, display scale) of the primary screen, or None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes.wintypes  # inside: only needed on Windows

        user32 = ctypes.windll.user32
        user32.SetProcessDPIAware()  # without it Windows reports scaled-down numbers
        rect = ctypes.wintypes.RECT()
        if not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
            return None
        dpi = user32.GetDpiForSystem() if hasattr(user32, "GetDpiForSystem") else 96
        return (rect.left, rect.top, rect.right, rect.bottom), max(dpi, 96) / 96
    except (OSError, AttributeError):
        return None


def choose_window() -> WindowGeometry:
    measured = query_work_area()
    return fit_window(*measured) if measured else default_window()


# ---------- main ----------

def main() -> int:
    setup_logging()
    log.info("Rulemark desktop %s starting (frozen=%s)", rulemark.__version__,
             getattr(sys, "frozen", False))

    lock = acquire_single_instance()
    if lock is None:
        log.info("another instance is running; exiting")
        show_message("Rulemark is already open.")
        return 0

    if not webview2_installed():
        log.error("WebView2 runtime not found")
        show_message(WEBVIEW2_MISSING_MESSAGE, error=True)
        return 1

    try:
        notes_file = _local_appdata() / "rulemark.sqlite"
        running = start_server(build_demo_app(notes_file, viewing_log_file()))
    except sqlite3.Error:
        log.exception("cannot open the saved levels")
        show_message(f"Rulemark could not open your saved levels, messages and rules:\n{notes_file}\n"
                     "Rename or delete that file, then start Rulemark again.", error=True)
        return 1
    except ServerStartError as exc:
        log.exception("server failed to start")
        show_message(f"Rulemark could not start its local server ({exc}).\n"
                     f"Details: {_local_appdata() / 'logs' / 'desktop.log'}", error=True)
        return 1

    try:
        import webview  # lazy: CI on Linux has no pywebview, and tests never open a window

        geo = choose_window()
        log.info("window %sx%s at %s,%s", geo.width, geo.height, geo.x, geo.y)
        webview.create_window(
            window_title(), running.url, width=geo.width, height=geo.height,
            x=geo.x, y=geo.y, min_size=geo.min_size,
        )
        # edgechromium is forced so a missing runtime is an error, not a silent
        # fall-back to the old Internet Explorer engine.
        webview.start(
            gui="edgechromium", debug=False,
            storage_path=str(_local_appdata() / "webview"),
        )
    except Exception:
        log.exception("window failed")
        show_message("Rulemark could not open its window. Details: "
                     f"{_local_appdata() / 'logs' / 'desktop.log'}", error=True)
        return 1
    finally:
        # webview.start() returns when the window is closed.
        if not stop_server(running):
            log.warning("forcing exit")
            logging.shutdown()
            os._exit(0)  # safety net: never leave a hidden process behind
        lock.release()
    return 0


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(main())
