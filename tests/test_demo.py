"""The demo market: fictional, deterministic, continuous across days, paced by a schedule."""
import asyncio
import math
from datetime import timedelta

import pandas as pd
import pytest

from rulemark import metrics
from rulemark.demo import DEMO_INDEX, DEMO_STOCKS, DEMO_SYMBOLS, DemoProvider, Pacer

# Real tickers the demo must never use: the repo is public and ships no market data.
REAL_TICKERS = {
    "AAPL", "MSFT", "GOOG", "GOOGL", "AMZN", "TSLA", "NVDA", "META", "NFLX", "AMD", "INTC",
    "SPY", "QQQ", "DIA", "IWM", "VOO", "JPM", "BAC", "KO", "PEP", "DIS", "BA", "F", "GM",
    "T", "V", "MA", "XOM", "CVX", "WMT", "NIO", "PLTR", "UBER", "SNAP", "COIN", "GME", "AMC",
}


async def take(provider, n):
    out = []
    async for item in provider.stream(set(DEMO_SYMBOLS)):
        out.append(item)
        if len(out) == n:
            break
    return out


def test_symbols_are_fictional_and_include_an_index():
    assert len(DEMO_STOCKS) >= 5
    assert DEMO_INDEX in DEMO_SYMBOLS
    assert not REAL_TICKERS & set(DEMO_SYMBOLS)
    assert len(set(DEMO_SYMBOLS)) == len(DEMO_SYMBOLS)


@pytest.mark.asyncio
async def test_history_gives_every_symbol_a_year_and_betas_that_are_not_all_zero():
    provider = DemoProvider(seed=7, speed=math.inf)
    start = provider.start_day - timedelta(days=500)
    bars = {s: await provider.get_daily_bars(s, start, provider.start_day) for s in DEMO_SYMBOLS}
    assert all(len(b) >= 252 for b in bars.values())

    def series(symbol):
        return pd.Series([b.close for b in bars[symbol]], [b.ts.date() for b in bars[symbol]])

    betas = {s.symbol: metrics.beta(series(s.symbol), series(DEMO_INDEX)) for s in DEMO_STOCKS}
    # Right way: stocks follow the index at roughly their configured beta.
    assert all(0.4 < b < 2.2 for b in betas.values()), betas
    # Wrong way (independent walks) would put every beta near 0: the spread must show up.
    assert max(betas.values()) - min(betas.values()) > 0.3, betas


@pytest.mark.asyncio
async def test_same_seed_same_ticks_different_seed_different_ticks():
    a = await take(DemoProvider(seed=7, speed=math.inf), 500)
    b = await take(DemoProvider(seed=7, speed=math.inf), 500)
    c = await take(DemoProvider(seed=8, speed=math.inf), 500)
    assert a == b and a != c


@pytest.mark.asyncio
async def test_stream_continues_on_the_next_weekday_from_where_the_last_day_ended():
    provider = DemoProvider(seed=7, speed=math.inf)
    first_day = provider.start_day
    last_of_day1: dict[str, float] = {}
    first_of_day2: dict[str, float] = {}
    previous_ts = None
    day2 = None
    async for tick in provider.stream(set(DEMO_SYMBOLS)):
        day = tick.ts.date()
        assert previous_ts is None or tick.ts >= previous_ts  # time never runs backwards
        previous_ts = tick.ts
        if day == first_day:
            last_of_day1[tick.symbol] = tick.price
        else:
            day2 = day2 or day
            assert day == day2
            first_of_day2.setdefault(tick.symbol, tick.price)
            if len(first_of_day2) == len(DEMO_SYMBOLS):
                break
    assert day2 is not None and day2 > first_day and day2.weekday() < 5
    for symbol, price in first_of_day2.items():
        # The old looping replay restarted every day at the same level: a jump.
        assert abs(price / last_of_day1[symbol] - 1) < 0.05, symbol


@pytest.mark.asyncio
async def test_warmup_fills_the_start_of_the_first_day_without_waiting():
    waits = []
    now = [0.0]

    async def fake_sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    provider = DemoProvider(
        seed=7, speed=60.0, warmup_minutes=30, sleep=fake_sleep, clock=lambda: now[0]
    )
    ticks = await take(provider, 3000)
    sim_seconds = (ticks[-1].ts - ticks[0].ts).total_seconds()
    assert sim_seconds > 30 * 60  # we are past the warm-up
    # Only the time after the first 30 simulated minutes is paced (60x), so the
    # total wait is at most that part / 60. Without warm-up it would be sim/60.
    assert sum(waits) == pytest.approx((sim_seconds - 30 * 60) / 60, abs=0.5)


# ---------- the pacer ----------

@pytest.mark.asyncio
async def test_pacer_keeps_to_a_schedule_and_catches_up_after_a_stall():
    now = [0.0]
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    pacer = Pacer(speed=10.0, clock=lambda: now[0], sleep=fake_sleep)
    for _ in range(10):  # 10 simulated seconds in 1 s gaps -> 1 s of wall time
        await pacer(1.0)
    assert now[0] == pytest.approx(1.0)

    now[0] += 5.0  # the machine stalls for 5 s: we are far behind schedule
    before = len(slept)
    for _ in range(10):  # the next 1 s of schedule is already past, so no real waiting
        await pacer(1.0)
    assert sum(slept[before:]) == 0.0

    # Wrong way for comparison: sleeping dt/speed per tick ignores overshoot, so
    # each sleep that overshoots is never repaid. The pacer's total wall time is
    # bounded by the schedule instead.
    assert now[0] == pytest.approx(1.0 + 5.0)


@pytest.mark.asyncio
async def test_pacer_with_infinite_speed_never_waits_but_still_yields_to_the_loop():
    pacer = Pacer(speed=math.inf)
    await asyncio.wait_for(pacer(1000.0), timeout=1)
