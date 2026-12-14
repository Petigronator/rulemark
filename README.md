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
| Desktop app wrapper and phone install | Planned |
| The user's own rules and alerts to Telegram, with a "why I set this rule" note | Planned |
| Multi-user SaaS: per-user watchlists, rules and alerts | Planned |

## Architecture

| Layer | Module | Role |
|---|---|---|
| Data providers | `rulemark/providers/` | One `MarketDataProvider` interface for every feed. `ReplayProvider` replays seeded synthetic or recorded data, so the app runs with no API keys and outside market hours |
| Market state | `rulemark/market_state.py`, `rulemark/bars.py` | Daily history plus today's open, high, low and last; 1-minute bars built from ticks; out-of-order ticks rejected and counted |
| Metrics | `rulemark/metrics.py`, `rulemark/metrics_engine.py` | Pure, tested functions; the engine returns `None` rather than `NaN` whenever a value cannot be computed honestly |
| Demo market | `rulemark/demo.py` | Fictional companies and index, seeded and endless: every simulated day continues where the last one ended |
| Server | `rulemark/app.py`, `rulemark/hub.py`, `rulemark/explain.py` | FastAPI: REST for the first picture, one websocket for live updates (coalesced to at most 20 per symbol per second), and the numbers behind every metric. One `get_current_user()` is the single sign-in swap point for the later SaaS |
| Front end | `rulemark/static/` | Plain HTML, CSS and JavaScript, no build step. English and Hebrew strings live in one `i18n.json` |
| Config | `rulemark/config.py` | Settings from environment variables via pydantic-settings; secrets stay in a git-ignored `.env` |

Planned on top: SQLite moving to Postgres through SQLAlchemy, and every table keyed by
`user_id`, so the personal version grows into a SaaS without a rewrite.

## Testing

```
142 passed · ruff clean · GitHub Actions on every push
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
