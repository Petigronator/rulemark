"""Release leak check: fails (exit 1) if the app folder contains anything that must
never be public (lesson 8: secrets, .env files, real or recorded market data, test
fixtures, or the optional data/Telegram packages the demo does not use).

Usage: python scripts/check_bundle.py dist/Rulemark [--env-file .env | --no-env-file]

Reports name the offending FILE only, never the secret itself.
"""
import argparse
import re
import sys
from pathlib import Path, PurePosixPath

REQUIRED = ("Rulemark.exe", "THIRD_PARTY_LICENSES.txt", "_internal/rulemark/static/index.html")
FORBIDDEN_DIRS = {"tests", "test", "fixtures", "data", "refdata", "yfinance", "telegram", "curl_cffi",
                  "pytest", "_pytest",
                  "kokoro_onnx", "phonemizer", "espeakng_loader", "onnxruntime"}  # GPL parts and what pulls them in
FORBIDDEN_SUFFIXES = {".sqlite", ".sqlite3", ".db", ".csv", ".parquet", ".feather", ".pkl"}
SECRET_NAMES = ("ALPACA_API_KEY", "ALPACA_API_SECRET", "FINNHUB_API_KEY",
                "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "APP_ACCESS_TOKEN", "SEC_USER_AGENT")
# NAME=value with a non-empty value, quoted or not, on one line. An empty placeholder (as in
# .env.example) is fine. SEC_USER_AGENT starts with a first name, so one letter is enough.
ASSIGNMENT = re.compile(
    rb"(?:" + "|".join(SECRET_NAMES).encode() + rb")[ \t]*=[ \t]*[\"']?[^\s\"'=]{4,}"
    rb"|SEC_USER_AGENT[ \t]*=[ \t]*[\"']?[^\s\"'=]", re.IGNORECASE
)
TELEGRAM_TOKEN = re.compile(rb"\b\d{8,10}:[A-Za-z0-9_-]{35}\b")
SECRETISH_KEY = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|CHAT_ID|USER_AGENT", re.IGNORECASE)
# Real reference lists (Nasdaq Trader, SEC) hold no secret, and their licence terms are not
# cleared for redistribution. Besides the allowlist (which already refuses their file names)
# the CONTENT is checked, so a list saved under an allowed name such as app.js is found too.
# Compiled code is skipped: the fictional demo list lives inside the exe, compressed.
REFERENCE_SIGNATURES = (b"Symbol|Security Name|", b'"cik_str"', b"File Creation Time:")
# Part of Windows 10 and 11. In a bundle they come from some other program on the build PC.
WINDOWS_LIBRARY = re.compile(r"(?:api-ms-win-.*|ucrtbase)\.dll$", re.IGNORECASE)
BINARY_SUFFIXES = {".exe", ".pyd", ".dll", ".zip", ".png", ".jar"}


# ---- ALLOWLIST: a file may ship only if a rule here says so. Anything else fails. ----
# This is what stops reference data (e.g. nasdaqlisted.txt, company_tickers.json): such
# files hold no secret, so only "not on the list" can catch them. A genuinely new asset
# or a third-party package update that adds a file type will fail the build once; add
# it here on purpose, after looking at it.
STATIC = "_internal/rulemark/static/"
VENDOR = STATIC + "vendor/"
ROOT_FILES = {"Rulemark.exe", "THIRD_PARTY_LICENSES.txt"}
STATIC_EXTENSIONS = {".html", ".js", ".css", ".png", ".svg"}
STATIC_EXACT = {STATIC + "i18n.json", STATIC + "manifest.json"}  # no other .json in the app
VENDOR_EXACT = {VENDOR + n for n in (
    "LICENSE-lightweight-charts.txt", "NOTICE-lightweight-charts.txt", "README.md",
    "lightweight-charts.standalone.production.js")}
EXACT_FILES = ROOT_FILES | STATIC_EXACT | VENDOR_EXACT | {
    "_internal/base_library.zip",
    "_internal/tzdata/zones",  # tzdata package index of zone names
    "_internal/pythonnet/runtime/Python.Runtime.deps.json",
    "_internal/pythonnet/runtime/Python.Runtime.xml",
}
DIST_INFO_NAMES = {"METADATA", "RECORD", "WHEEL", "INSTALLER", "REQUESTED",
                   "top_level.txt", "entry_points.txt", "DELVEWHEEL"}
# (folder prefix, allowed extensions; "" = no extension)
PREFIX_RULES = (
    ("_internal/tzdata/zoneinfo/", {"", ".tab", ".zi"}),  # time-zone database (incl. the "zones" index)
    ("_internal/pandas/io/formats/templates/", {".tpl"}),
    ("_internal/webview/js/", {".js"}),
    ("_internal/webview/lib/", {".dll", ".jar"}),
)
RUNTIME_EXTENSIONS = {".pyd", ".dll"}  # compiled code anywhere under _internal


def on_allowlist(rel: str) -> bool:
    if rel in EXACT_FILES:
        return True
    path = PurePosixPath(rel)
    ext = path.suffix.lower()
    if rel.startswith(STATIC) and not rel.startswith(VENDOR):
        return "/" not in rel[len(STATIC):] and ext in STATIC_EXTENSIONS
    parts = path.parts
    if len(parts) >= 3 and parts[0] == "_internal" and parts[1].endswith(".dist-info"):
        in_licences = len(parts) >= 4 and parts[2] == "licenses"
        return path.name in DIST_INFO_NAMES or (in_licences and ext in {"", ".txt", ".md"})
    for prefix, exts in PREFIX_RULES:
        if rel.startswith(prefix):
            return ext in exts
    return parts[0] == "_internal" and ext in RUNTIME_EXTENSIONS


def is_env_file(name: str) -> bool:
    lower = name.lower()
    return lower == ".env" or lower.startswith(".env.") or lower.endswith(".env")


def secret_values(env_file: Path | None) -> list[bytes]:
    """Real secret values from the local .env, so the bundle can be searched for them."""
    if env_file is None or not env_file.is_file():
        return []
    values = []
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        key, sep, value = line.partition("=")
        value = value.strip().strip("\"'")
        if sep and SECRETISH_KEY.search(key) and len(value) >= 8:
            values.append(value.encode())
    return values


def scan(bundle: Path, env_file: Path | None = None) -> list[str]:
    bundle = Path(bundle)
    problems = [f"missing required file: {rel}" for rel in REQUIRED if not (bundle / rel).is_file()]
    real_values = secret_values(env_file)
    for path in sorted(bundle.rglob("*")):
        rel = path.relative_to(bundle).as_posix()
        if path.is_dir():
            if path.name.lower() in FORBIDDEN_DIRS:
                problems.append(f"forbidden folder: {rel}/")
            continue
        if not on_allowlist(rel):
            problems.append(f"not on the allowlist: {rel}")
        if WINDOWS_LIBRARY.match(path.name):
            problems.append(f"Windows system library copied from this PC: {rel}")
        if is_env_file(path.name):
            problems.append(f"env file in bundle: {rel}")
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append(f"data file in bundle: {rel}")
        content = path.read_bytes()
        if ASSIGNMENT.search(content):
            problems.append(f"secret assignment (NAME=value) in: {rel}")
        if TELEGRAM_TOKEN.search(content):
            problems.append(f"Telegram-token-shaped string in: {rel}")
        if path.suffix.lower() not in BINARY_SUFFIXES and any(sig in content for sig in REFERENCE_SIGNATURES):
            problems.append(f"reference list content (ticker data) in: {rel}")
        if any(v in content for v in real_values):
            problems.append(f"a value from your local .env is inside: {rel}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bundle", type=Path)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--env-file", type=Path, default=Path(".env"))
    group.add_argument("--no-env-file", action="store_true")
    args = ap.parse_args(argv)
    env_file = None if args.no_env_file else args.env_file
    problems = scan(args.bundle, env_file)
    if problems:
        print(f"check_bundle: FAIL ({len(problems)} problem(s)) in {args.bundle}")
        for p in problems:
            print(f"  - {p}")
        return 1
    count = sum(1 for p in Path(args.bundle).rglob("*") if p.is_file())
    print(f"check_bundle: OK, {count} files scanned in {args.bundle}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
