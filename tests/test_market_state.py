"""MarketState, MetricsEngine and 1-minute bars (plan sections 3b, 5, 8 step 5).

The key test is "live = batch": after a replay, the metrics kept up to date
tick by tick must equal a from-scratch calculation on the complete data. The
batch side here is written independently (pandas and plain loops), not by
calling the engine again, so a wrong assembly of the live state is caught.
"""
import math
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from rulemark import metrics
from rulemark.bars import MinuteBarBuilder, build_minute_bars
from rulemark.market_state import MarketState
from rulemark.metrics_engine import MetricsEngine
from rulemark.providers.base import Bar, Tick
from rulemark.providers.replay import ReplayProvider

NY = ZoneInfo("America/New_York")
DAY = date(2026, 11, 20)
SYMBOLS = ["AAA", "SPY"]
TOL = 1e-9


def tick(sym, h, m, s, price, size=1.0, day=DAY):
    return Tick(sym, datetime(day.year, day.month, day.day, h, m, s, tzinfo=NY), price, size, "test")


def daily_bar(sym, day, o, h, low, c):
    return Bar(sym, datetime(day.year, day.month, day.day, tzinfo=NY), o, h, low, c, 1000.0)


async def replay_everything():
    """Run the whole synthetic day through MarketStates; return what a test needs."""
    provider = ReplayProvider.synthetic(SYMBOLS, day=DAY, seed=11, speed=math.inf)
    start = DAY - timedelta(days=500)
    history = {s: await provider.get_daily_bars(s, start, DAY) for s in SYMBOLS}
    states = {s: MarketState(s, history[s]) for s in SYMBOLS}
    ticks = []
    async for t in provider.stream(set(SYMBOLS)):
        states[t.symbol].on_tick(t)
        ticks.append(t)
    return provider, history, states, ticks


# ---------- 1-minute bars ----------

def reference_minute_bars(ticks):
    """Independent OHLCV per (symbol, minute) with pandas."""
    df = pd.DataFrame(
        {"sym": t.symbol, "minute": t.ts.replace(second=0, microsecond=0),
         "price": t.price, "size": t.size} for t in ticks
    )
    g = df.groupby(["sym", "minute"], sort=True)["price"]
    out = pd.DataFrame({
        "open": g.first(), "high": g.max(), "low": g.min(), "close": g.last(),
        "volume": df.groupby(["sym", "minute"])["size"].sum(),
    })
    return out


@pytest.mark.asyncio
async def test_bars_built_from_ticks_equal_the_ohlc_of_those_ticks():
    _, _, _, ticks = await replay_everything()
    ref = reference_minute_bars(ticks)
    for sym in SYMBOLS:
        built = build_minute_bars([t for t in ticks if t.symbol == sym])
        expected = ref.loc[sym]
        assert len(built) == len(expected)
        for bar, (minute, row) in zip(built, expected.iterrows(), strict=True):
            assert bar.ts == minute
            assert (bar.open, bar.high, bar.low, bar.close) == (
                row["open"], row["high"], row["low"], row["close"])
            assert bar.volume == pytest.approx(row["volume"], abs=TOL)


def test_builder_emits_each_bar_once_when_the_minute_rolls_over():
    b = MinuteBarBuilder("AAA")
    assert b.update(tick("AAA", 10, 0, 5, 100, 2)) is None
    assert b.update(tick("AAA", 10, 0, 40, 103, 3)) is None
    assert b.update(tick("AAA", 10, 0, 50, 99, 1)) is None
    done = b.update(tick("AAA", 10, 1, 2, 101, 4))
    assert done == Bar("AAA", datetime(2026, 11, 20, 10, 0, tzinfo=NY), 100, 103, 99, 99, 6)
    cur = b.current
    assert (cur.ts.minute, cur.open, cur.high, cur.low, cur.close, cur.volume) == (1, 101, 101, 101, 101, 4)


def test_current_candle_updates_on_every_tick():
    b = MinuteBarBuilder("AAA")
    seen = []
    for s, p in [(1, 10), (2, 12), (3, 9), (4, 11)]:
        b.update(tick("AAA", 10, 0, s, p))
        seen.append((b.current.open, b.current.high, b.current.low, b.current.close))
    assert seen == [(10, 10, 10, 10), (10, 12, 10, 12), (10, 12, 9, 9), (10, 12, 9, 11)]


def test_builder_rejects_ticks_that_go_back_in_time_or_other_symbols():
    b = MinuteBarBuilder("AAA")
    b.update(tick("AAA", 10, 5, 0, 100))
    with pytest.raises(ValueError):
        b.update(tick("AAA", 10, 4, 59, 100))
    with pytest.raises(ValueError):
        b.update(tick("BBB", 10, 5, 1, 100))


def test_wrong_way_bars_by_tick_count_differ_from_bars_by_minute():
    """Wrong way: close a bar every N ticks. A bar is a span of clock time."""
    ticks = [tick("AAA", 10, m, s, 100 + m + s / 100) for m in range(3) for s in (1, 20, 40)]
    by_minute = build_minute_bars(ticks)
    by_count = [ticks[i:i + 4] for i in range(0, len(ticks), 4)]  # 4 per "bar"
    assert len(by_minute) == 3
    assert [len(c) for c in by_count] != [3, 3, 3]


# ---------- MarketState ----------

def test_state_tracks_the_running_day():
    hist = [daily_bar("AAA", DAY - timedelta(days=d), 10, 11, 9, 10) for d in (3, 2, 1)]
    s = MarketState("AAA", hist)
    for args in [(9, 30, 1, 10.5), (9, 30, 9, 11.5), (9, 31, 0, 10.0), (9, 31, 5, 10.2)]:
        s.on_tick(tick("AAA", *args))
    assert (s.today_open, s.today_high, s.today_low, s.last_price) == (10.5, 11.5, 10.0, 10.2)
    assert s.tick_count == 4
    assert s.intraday.max_drawdown == pytest.approx(10.0 / 11.5 - 1)


def test_on_tick_returns_the_finished_bar_only_at_a_minute_change():
    s = MarketState("AAA", [])
    assert s.on_tick(tick("AAA", 9, 30, 1, 10)) is None
    bar = s.on_tick(tick("AAA", 9, 31, 1, 11))
    assert bar is not None and bar.ts.minute == 30 and bar.close == 10


def test_late_tick_is_rejected_and_counted():
    s = MarketState("AAA", [])
    s.on_tick(tick("AAA", 10, 0, 10, 100))
    assert s.on_tick(tick("AAA", 10, 0, 9, 50)) is None
    assert s.last_price == 100 and s.tick_count == 1 and s.late_ticks == 1


def test_state_refuses_another_symbols_tick():
    with pytest.raises(ValueError):
        MarketState("AAA", []).on_tick(tick("BBB", 10, 0, 0, 10))


def test_new_day_folds_the_old_day_into_history_and_resets_intraday():
    s = MarketState("AAA", [])
    s.on_tick(tick("AAA", 9, 30, 0, 10))
    s.on_tick(tick("AAA", 15, 59, 0, 12))
    s.on_tick(tick("AAA", 9, 30, 0, 11, day=DAY + timedelta(days=1)))
    assert list(s.closes) == [12]
    assert (list(s.highs), list(s.lows)) == ([12], [10])
    assert (s.today_open, s.today_high, s.today_low) == (11, 11, 11)
    assert s.intraday.high == 11 and s.intraday.max_drawdown == 0


def test_a_history_bar_for_today_is_replaced_by_the_live_day():
    """A restart mid-session can fetch a partial bar for today; counting it
    next to the live provisional close would count today twice."""
    hist = [daily_bar("AAA", DAY - timedelta(days=1), 10, 11, 9, 10),
            daily_bar("AAA", DAY, 10, 10.5, 9.9, 10.1)]
    s = MarketState("AAA", hist)
    s.on_tick(tick("AAA", 9, 30, 0, 10.2))
    assert len(s.closes) == 1


# ---------- MetricsEngine ----------

def test_metrics_are_none_not_nan_when_history_is_short():
    hist = [daily_bar("AAA", DAY - timedelta(days=d), 10, 12, 9, 10 + d % 2) for d in (3, 2, 1)]
    s = MarketState("AAA", hist)
    s.on_tick(tick("AAA", 10, 0, 0, 10.5))
    m = MetricsEngine().compute(s)
    assert m.volatility[10] is None and m.volatility[60] is None
    assert m.atr is None and m.beta is None  # no market state, fewer than 14 bars
    assert m.price == 10.5
    values = [v for v in (*m.volatility.values(), m.max_drawdown, m.intraday_drawdown) if v is not None]
    assert values and not any(math.isnan(v) for v in values)


def test_metrics_before_any_tick_use_history_only():
    hist = [daily_bar("AAA", DAY - timedelta(days=d), 10, 13, 9, 10 + d % 3) for d in range(30, 0, -1)]
    m = MetricsEngine().compute(MarketState("AAA", hist))
    assert m.price == hist[-1].close
    assert m.intraday_drawdown == 0 and m.volatility[20] is not None


def independent_batch(history, ticks, sym, market_sym="SPY"):
    """From-scratch numbers for `sym` on the complete data (no engine code)."""
    def series(s):
        h = [b for b in history[s]]
        mine = [t for t in ticks if t.symbol == s]
        idx = [b.ts.date() for b in h] + [mine[-1].ts.date()]
        close = [b.close for b in h] + [mine[-1].price]
        return pd.Series(close, index=idx), mine, h

    close, mine, h = series(sym)
    out = {}
    logret = np.log(close).diff().dropna()
    for n in (10, 20, 30, 60):
        out[f"vol{n}"] = logret.tail(n).std() * math.sqrt(252)
    last252 = close.tail(252)
    out["dd"] = (last252 / last252.cummax() - 1).min()
    px = pd.Series([t.price for t in mine])
    dd = px / px.cummax() - 1
    out["idd"], out["idd_max"] = dd.iloc[-1], dd.min()

    mclose, _, _ = series(market_sym)
    both = pd.concat({"s": close, "m": mclose}, axis=1, join="inner").dropna()
    r = both.pct_change().dropna().tail(252)
    out["beta"] = r["s"].cov(r["m"]) / r["m"].var()

    # ATR: Wilder, N=14, with today's provisional bar appended
    hi = [b.high for b in h] + [px.max()]
    lo = [b.low for b in h] + [px.min()]
    cl = list(close.to_numpy())
    tr = [hi[0] - lo[0]] + [
        max(hi[i] - lo[i], abs(hi[i] - cl[i - 1]), abs(lo[i] - cl[i - 1]))
        for i in range(1, len(cl))
    ]
    atr = sum(tr[:14]) / 14
    for x in tr[14:]:
        atr = (atr * 13 + x) / 14
    out["atr"], out["atr_pct"] = atr, atr / cl[-1]
    return out


@pytest.mark.asyncio
async def test_live_equals_batch_after_a_full_replay():
    _, history, states, ticks = await replay_everything()
    engine = MetricsEngine()
    for sym in SYMBOLS:
        live = engine.compute(states[sym], market=states["SPY"])
        batch = independent_batch(history, ticks, sym)
        got = {
            "vol10": live.volatility[10], "vol20": live.volatility[20],
            "vol30": live.volatility[30], "vol60": live.volatility[60],
            "dd": live.max_drawdown,
            "idd": live.intraday_drawdown, "idd_max": live.intraday_max_drawdown,
            "beta": live.beta, "atr": live.atr, "atr_pct": live.atr_pct,
        }
        assert got.keys() == batch.keys()
        for key, expected in batch.items():
            assert got[key] == pytest.approx(expected, abs=TOL, rel=0), f"{sym} {key}"
    assert engine.compute(states["SPY"], market=states["SPY"]).beta == pytest.approx(1.0, abs=TOL)


@pytest.mark.asyncio
async def test_live_equals_batch_holds_at_every_point_not_just_the_end():
    """Checkpoints during the replay, against a batch run on the prefix."""
    provider = ReplayProvider.synthetic(SYMBOLS, day=DAY, seed=3, speed=math.inf)
    history = {s: await provider.get_daily_bars(s, DAY - timedelta(days=500), DAY) for s in SYMBOLS}
    states = {s: MarketState(s, history[s]) for s in SYMBOLS}
    seen = []
    async for t in provider.stream(set(SYMBOLS)):
        states[t.symbol].on_tick(t)
        seen.append(t)
        if len(seen) in (2000, 6000, 9000):
            have = {s: any(x.symbol == s for x in seen) for s in SYMBOLS}
            assert all(have.values())
            live = MetricsEngine().compute(states["AAA"], market=states["SPY"])
            batch = independent_batch(history, seen, "AAA")
            assert live.volatility[20] == pytest.approx(batch["vol20"], abs=TOL, rel=0)
            assert live.beta == pytest.approx(batch["beta"], abs=TOL, rel=0)
            assert live.atr == pytest.approx(batch["atr"], abs=TOL, rel=0)


@pytest.mark.asyncio
async def test_wrong_way_price_level_deviation_would_fail_the_batch_comparison():
    """Wrong way: standard deviation of price levels (the 2024 prototype).
    The comparison above is tight enough to reject it."""
    _, history, states, ticks = await replay_everything()
    batch = independent_batch(history, ticks, "AAA")
    closes = [b.close for b in history["AAA"]][-60:]
    prototype_style = float(np.std(closes, ddof=1))
    assert prototype_style != pytest.approx(batch["vol60"], abs=TOL, rel=0)
    live = MetricsEngine().compute(states["AAA"], market=states["SPY"])
    assert live.volatility[60] == pytest.approx(batch["vol60"], abs=TOL, rel=0)


@pytest.mark.asyncio
async def test_metrics_are_scale_independent():
    """Same market with every price x10 gives the same metrics."""
    provider = ReplayProvider.synthetic(SYMBOLS, day=DAY, seed=5, speed=math.inf)
    hist = {s: await provider.get_daily_bars(s, DAY - timedelta(days=500), DAY) for s in SYMBOLS}
    a = {s: MarketState(s, hist[s]) for s in SYMBOLS}
    b = {s: MarketState(s, [Bar(x.symbol, x.ts, x.open * 10, x.high * 10, x.low * 10,
                                 x.close * 10, x.volume) for x in hist[s]]) for s in SYMBOLS}
    async for t in provider.stream(set(SYMBOLS)):
        a[t.symbol].on_tick(t)
        b[t.symbol].on_tick(Tick(t.symbol, t.ts, t.price * 10, t.size, t.source))
    ma = MetricsEngine().compute(a["AAA"], market=a["SPY"])
    mb = MetricsEngine().compute(b["AAA"], market=b["SPY"])
    assert ma.volatility[30] == pytest.approx(mb.volatility[30], abs=1e-9, rel=0)
    assert ma.max_drawdown == pytest.approx(mb.max_drawdown, abs=1e-9, rel=0)
    assert ma.beta == pytest.approx(mb.beta, abs=1e-9, rel=0)
    assert ma.atr_pct == pytest.approx(mb.atr_pct, abs=1e-9, rel=0)


def test_engine_uses_metrics_module_definitions():
    """Known small case: [100, 110, 99] plus a live tick at 99 is a flat last day."""
    hist = [daily_bar("AAA", DAY - timedelta(days=2), 100, 100, 100, 100),
            daily_bar("AAA", DAY - timedelta(days=1), 110, 110, 110, 110)]
    s = MarketState("AAA", hist)
    s.on_tick(tick("AAA", 10, 0, 0, 99))
    m = MetricsEngine(windows=(2,)).compute(s)
    assert m.max_drawdown == pytest.approx(-0.1)
    assert m.volatility[2] == pytest.approx(metrics.annualized_volatility([100, 110, 99], 2))
    assert m.volatility[2] == pytest.approx(2.25253, abs=1e-4)


# ---------- the provider now derives intraday bars from its ticks ----------

@pytest.mark.asyncio
async def test_replay_provider_serves_intraday_bars_built_from_its_ticks():
    provider, _, _, ticks = await replay_everything()
    bars = await provider.get_intraday_bars("AAA", DAY)
    assert bars == build_minute_bars([t for t in ticks if t.symbol == "AAA"])
    assert len(bars) == 390 or len(bars) == 391  # one regular session of minutes
    assert await provider.get_intraday_bars("AAA", DAY - timedelta(days=1)) == []
