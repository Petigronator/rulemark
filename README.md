# Rulemark

**Real-time risk insights for active investors and traders. Insights, never signals.**

[![CI](https://github.com/Petigronator/rulemark/actions/workflows/ci.yml/badge.svg)](https://github.com/Petigronator/rulemark/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Status: in development](https://img.shields.io/badge/status-in%20development-orange)

Active traders set their rules while they are calm: a stop, an exit level, the reason they
bought. Then the market moves hard, and the rules get broken: a cancelled stop, a panic
sell, a FOMO entry. Rulemark keeps the risk of every position in plain sight, updates it
with every trade, and puts the trader's own rules next to the live chart, so decisions are
made with a clear head and regretted less.

> Rulemark never tells anyone to buy or sell. Every insight is a factual statement with its
> calculation shown, the same for every user, for example *"volatility is 2.3x its 30-day
> average"* or *"price has reached the level you set in your own rule"*.

![The demo: live watchlist, candle chart and risk metrics with their calculations](docs/screenshots/watchlist.png)

![The viewing log: how many times you switched to each ticker, when, and your own rule next to it](docs/screenshots/viewing-log.png)

*Simulated market: fictional tickers, invented prices.*

## Why it exists

Rulemark started as a 2024 university project: a desktop calculator for a stock's standard
deviation and variance. Rebuilding it as a product exposed a classic mistake in the
original: risk was measured on **prices** instead of **returns**. A stock rising steadily
from $100 to $200 scored a "risk" of about 29, and a $10 stock could not be compared with a
$500 one. The rebuild measures volatility on returns, and regression tests lock the
mistake out for good (see [Testing](#testing)).

## Features

| Area | Status |
|---|---|
| Risk metrics on returns: annualised volatility (10/20/30/60-day), max drawdown, intraday drawdown, beta vs. an index, ATR and ATR% | Done |
| Streaming engine: 1-minute candles built from individual trades; every metric recomputed on each tick (about 1 ms) | Done |
| Pluggable market-data providers behind one interface, plus a replay provider for keyless demos | Done |
| Live data from Alpaca (free IEX feed), with Finnhub and Yahoo as fallbacks | Next |
| Insight engine: a fixed catalogue of factual insights, each showing its formula and inputs | Planned |
| Browser demo on simulated data: live watchlist, live candlestick chart, metrics with "how is this calculated?", Hebrew (RTL) and English; PWA manifest and icons included (installing it in a browser is not yet verified) | Done (demo) |
| Windows desktop app (download, unzip, double-click; demo data only) | Done (see [Download](#download-the-windows-demo)) |
| Ticker ID card: full name, exchange, asset type, leverage wording and similar tickers, each with the rule that matched, to catch a wrong-ticker mistake. Fictional list in the demo; Nasdaq Trader and SEC lists in personal mode | Done |
| Message to yourself: set a price level, write why, and the message is waiting when the price gets there, read aloud by a synthetic voice if you like. Nothing is suggested; everything stays on your PC | Done |
| Viewing log: if you say yes, how many times you switched to each ticker or came back to it, and when, next to a rule you wrote for yourself. Counts only, no judgement. The download keeps the log in memory and erases it on close; run from source it is kept for 30 days on your PC | Done |
| Phone install | Planned |
| The user's own rules and alerts to Telegram, with a "why I set this rule" note | Planned |
| Multi-user SaaS: per-user watchlists, rules and alerts | Planned |

## Architecture

| Layer | Module | Role |
|---|---|---|
| Data providers | `rulemark/providers/` | One `MarketDataProvider` interface for every feed. `ReplayProvider` replays seeded synthetic or recorded data, so the app runs with no API keys and outside market hours |
| Market state | `rulemark/market_state.py`, `rulemark/bars.py` | Daily history plus today's open, high, low and last; 1-minute bars built from ticks; out-of-order ticks rejected and counted |
| Metrics | `rulemark/metrics.py`, `rulemark/metrics_engine.py` | Pure, tested functions; the engine returns `None` rather than `NaN` whenever a value cannot be computed honestly |
| Demo market | `rulemark/demo.py` | Fictional companies and index, seeded and endless: every simulated day continues where the last one ended |
| Server | `rulemark/app.py`, `rulemark/hub.py`, `rulemark/explain.py` | FastAPI: REST for the first picture, one websocket for live updates (coalesced to at most 20 per symbol per second), and the numbers behind every metric. One `get_current_user()` (`rulemark/users.py`) is the single sign-in swap point for the later SaaS |
| Your own levels | `rulemark/rules.py` | Levels and messages in one SQLite file on this PC; every trade is checked; deleted messages are overwritten, not only unlinked. Routes in `rulemark/rules_api.py` |
| Viewing log | `rulemark/viewing_log.py`, `rulemark/log_store.py`, `rulemark/kept_notes.py` | What counts as one look, the windows and the pauses; the log file; and, separately, what always stays: your answer and your own rules. Nothing is recorded before a yes. Routes in `rulemark/viewing_log_api.py` |
| AI voice (optional) | `rulemark/speech.py` | Reads English messages aloud with [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), made on this PC. Needs `requirements-voice.txt` and two model files; without them the Windows voices are used. Not in the download, because espeak-ng and phonemizer are GPL-3.0 |
| Front end | `rulemark/static/` | Plain HTML, CSS and JavaScript, no build step: one file per part of the screen, listed at the top of `app.js`. English and Hebrew strings live in one `i18n.json` |
| Desktop | `rulemark/desktop.py`, `packaging/`, `scripts/` | The same server in a native window (pywebview). Free port, clean shutdown, one instance at a time; locked to the simulated market |
| Config | `rulemark/config.py` | Settings from environment variables via pydantic-settings; secrets stay in a git-ignored `.env` |

Planned on top: SQLite moving to Postgres through SQLAlchemy, and every table keyed by
`user_id`, so the personal version grows into a SaaS without a rewrite.

## Testing

```
397 passed · ruff clean · GitHub Actions on every push
```

- **Test-first:** every module was written against failing tests first.
- **"Wrong way next to right way":** the price-vs-returns bug from the prototype is pinned by
  tests that compute both. Price standard deviation on a steady 100→200 ramp is about 29,
  while volatility on returns is below 0.05, and multiplying every price by 10 leaves
  volatility, drawdown and beta unchanged.
- **"Live = batch":** after a full replay, the streaming engine's metrics match an
  independent batch calculation (pandas and plain loops) to within 1e-9, at the end and at
  checkpoints mid-replay. Candles built from ticks match pandas OHLC and volume exactly.

## Run the demo

```bash
.venv/Scripts/python.exe -m rulemark      # Windows: .venv\Scripts\python.exe -m rulemark
```

Then open <http://127.0.0.1:8000>. No API keys are needed and it works at any hour.

What you see:

- **Watchlist:** six fictional stocks and a fictional market index, updating live: price,
  change, annualised volatility (10 and 30 days), 252-day max drawdown, intraday drawdown,
  beta against the index, and ATR%. Click a row to select it.
- **Candle chart** for the selected symbol: today's 1-minute candles (the current one moves
  with every trade) or daily candles.
- **Metrics panel:** every number has a "How is this calculated?" that opens the formula and
  the exact inputs, refreshed live.
- **English / Hebrew (RTL)** toggle, a "DEMO DATA" banner, the data source and freshness in the
  footer, and a disclaimer.

The demo market is **entirely simulated**. The company names, tickers and prices are invented
and come from a seeded random generator, so no real market data is in the repository or the
app. One simulated trading day takes about 6.5 minutes of real time (60x speed); days continue
one after another, with occasional sharp drops so the metrics have something to show. Change
`DEMO_SPEED`, `DEMO_SEED`, `APP_HOST` or `APP_PORT` in the environment or `.env` to adjust.
By default the server only listens on `127.0.0.1`, so it is reachable from your own PC only.

## Download the Windows demo

A ready-to-run Windows build of the demo. No Python and no installer; it only shows the
**simulated** market (fictional tickers, invented prices), never real data. What changed: [CHANGELOG](CHANGELOG.md).

1. Download `Rulemark-0.3.0-win-x64.zip` from the [Releases](../../releases) page.
2. Right-click the zip, choose **Extract All**, and open the extracted folder. Do not run it from inside the zip.
3. Double-click **`Rulemark.exe`**. A window opens in a few seconds.
4. **Windows SmartScreen warning ("Windows protected your PC"):** the app is not
   code-signed (certificates cost money; this is a free open-source demo), so Windows warns
   about every new unsigned program. Click **More info**, then **Run anyway**. You can check
   that your download is the published one first: `Get-FileHash .\Rulemark-0.3.0-win-x64.zip`
   in PowerShell must match the line in `SHA256SUMS.txt` on the release page.
5. To remove it: delete the folder, and `%LOCALAPPDATA%\Rulemark` (log file, window cache, your saved levels, messages, rules and the answer about the viewing log).

Needs Windows 10 or 11 (64-bit) and the Microsoft Edge WebView2 Runtime, which is already
part of Windows 11 and most Windows 10 PCs. If it is missing, Rulemark says so and links to
Microsoft's free download. Only one Rulemark can be open at a time. It uses a free local
port on `127.0.0.1` only; the app itself needs no internet connection. The zip contains
`THIRD_PARTY_LICENSES.txt` with the licence of every bundled open-source package.
Not supported in this version: macOS, Linux, Windows on ARM.

### Build it yourself

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-build.txt   # app + pywebview + PyInstaller
powershell -ExecutionPolicy Bypass -File scripts\build_desktop.ps1
```

`-ExecutionPolicy Bypass` applies to that one command only; it is needed because Windows
blocks unsigned `.ps1` files by default. The script stops at the first failing step:

1. pytest and ruff
2. PyInstaller (`packaging/rulemark.spec`, a folder build, no UPX, version info embedded)
3. `THIRD_PARTY_LICENSES.txt`, generated from the packages actually in the bundle
4. **leak check** (`scripts/check_bundle.py`): fails the build unless every file in the
   bundle is on an explicit allowlist, and also on any `.env`, secret-looking value, real
   data file or test fixture. This keeps secrets and licensed market data out of public builds.
5. `release/Rulemark-<version>-win-x64.zip` and `release/SHA256SUMS.txt`

Run the desktop window from source with `python -m rulemark.desktop`. The icon is a
placeholder "R" drawn by `packaging/make_icon.py`; replace `packaging/rulemark.ico` with your own to rebrand.

## Getting started

Requires Python 3.13.

```bash
git clone https://github.com/Petigronator/rulemark.git
cd rulemark
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt   # Windows
# .venv/bin/python -m pip install -r requirements.txt     # macOS / Linux
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check .
```

The tests need no API keys. To connect live data later, copy `.env.example` to `.env` and
fill in your own keys. `.env` is git-ignored and must never be committed.

## Roadmap

1. Live data from Alpaca, with automatic fallback to a second provider
2. Insight engine on top of the existing banned-words test, so no insight can read as a recommendation
3. Insight cards in the web app (the live table, chart and metrics are already in the demo)
4. Personal rules and Telegram alerts
5. Founder dogfooding, then demos to 5–10 active investors and traders
6. Multi-user SaaS

## Disclaimer

Rulemark is an analytics and education tool. It does not provide investment advice,
recommendations or trading signals, and nothing in it is an offer or solicitation to buy or
sell any security. Past behaviour of a security does not predict its future.

## Team

**Roy Petigrow** ([@Petigronator](https://github.com/Petigronator)): founder and product
owner. Roy sets the direction and makes every product decision.

Built with an AI agent team running in Claude Code under Roy's direction: a CTO for
architecture, a developer working test-first, QA, and research, legal-research and finance
agents for market, regulatory and data-licensing analysis.

## License

[MIT](LICENSE) © 2026 Roy Petigrow. Charting uses TradingView's
[lightweight-charts](https://github.com/tradingview/lightweight-charts) 5.4.0 (Apache-2.0),
vendored unmodified in `rulemark/static/vendor/` with its licence and notice, and with the
TradingView attribution logo left on as the licence requires.
