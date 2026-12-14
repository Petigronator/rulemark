"""Provider interface (plan section 3e) and the ReplayProvider.

`check_provider_contract` is written against the interface only, so every
future provider (Alpaca, Finnhub, ...) can be run through the same checks.
"""
import math
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from rulemark.providers.base import Bar, MarketDataProvider, Tick
from rulemark.providers.replay import (
    ReplayProvider,
    generate_daily_bars,
    generate_ticks,
)

NY = ZoneInfo("America/New_York")
DAY = date(2026, 11, 20)  # a Friday
SYMBOLS = {"AAA", "BBB", "SPY"}
LICENCES = {"personal-only", "redistribution"}


def make_provider(**kwargs) -> ReplayProvider:
    return ReplayProvider.synthetic(sorted(SYMBOLS), day=DAY, seed=7, **kwargs)


# ---------- the data types refuse bad values ----------

def ts(h=10, m=0, s=0):
    return datetime(2026, 11, 20, h, m, s, tzinfo=NY)


@pytest.mark.parametrize("price", [0.0, -1.0, math.nan, math.inf])
def test_tick_rejects_unusable_prices(price):
    with pytest.raises(ValueError):
        Tick("AAA", ts(), price, 1, "test")


def test_tick_rejects_naive_timestamp_and_negative_size():
    with pytest.raises(ValueError):
        Tick("AAA", datetime(2026, 11, 20, 10), 10.0, 1, "test")
    with pytest.raises(ValueError):
        Tick("AAA", ts(), 10.0, -1, "test")


def test_bar_rejects_inconsistent_ohlc():
    Bar("AAA", ts(), 10, 12, 9, 11, 100)  # fine
    with pytest.raises(ValueError):
        Bar("AAA", ts(), 10, 9, 9, 11, 100)  # high below close
    with pytest.raises(ValueError):
        Bar("AAA", ts(), 10, 12, 11, 11, 100)  # low above open
    with pytest.raises(ValueError):
        Bar("AAA", datetime(2026, 11, 20, 10), 10, 12, 9, 11, 100)  # naive


# ---------- the reusable contract ----------

async def check_provider_contract(provider: MarketDataProvider, symbols: set[str], day: date):
    assert isinstance(provider.name, str) and provider.name
    assert isinstance(provider.is_realtime, bool)
    assert provider.licence in LICENCES
    assert provider.max_stream_symbols >= 1

    # daily history: valid, sorted, no duplicate days, inside the range
    start = day - timedelta(days=60)
    for sym in symbols:
        bars = await provider.get_daily_bars(sym, start, day)
        assert bars, "expected some history"
        stamps = [b.ts for b in bars]
        assert stamps == sorted(stamps) and len(set(stamps)) == len(stamps)
        assert all(isinstance(b, Bar) and b.symbol == sym for b in bars)
        assert all(start <= b.ts.date() <= day for b in bars)

    intraday = await provider.get_intraday_bars(next(iter(symbols)), day)
    assert [b.ts for b in intraday] == sorted(b.ts for b in intraday)

    # stream: only requested symbols, only valid Ticks/Bars, time never goes back
    last = None
    seen = set()
    count = 0
    async for item in provider.stream(symbols):
        assert isinstance(item, (Tick, Bar))
        assert item.symbol in symbols
        if isinstance(item, Tick):
            assert item.price > 0 and item.ts.tzinfo is not None
            assert last is None or item.ts >= last, "ticks must be sorted by time"
            last = item.ts
        seen.add(item.symbol)
        count += 1
        if count >= 300:
            break
    assert seen <= symbols and seen, "stream produced nothing for the symbols"


@pytest.mark.asyncio
async def test_replay_provider_meets_the_contract():
    provider = make_provider(speed=math.inf)
    await check_provider_contract(provider, SYMBOLS, DAY)


@pytest.mark.asyncio
async def test_replay_provider_is_a_market_data_provider():
    # Structural check: the Protocol is runtime-checkable on its attributes.
    assert isinstance(make_provider(), MarketDataProvider)


# ---------- set_symbols ----------

@pytest.mark.asyncio
async def test_stream_only_yields_requested_symbols():
    provider = make_provider(speed=math.inf)
    got = {t.symbol async for t in provider.stream({"AAA"})}
    assert got == {"AAA"}


@pytest.mark.asyncio
async def test_set_symbols_takes_effect_mid_stream():
    provider = make_provider(speed=math.inf)
    after = []
    n = 0
    async for tick in provider.stream({"AAA", "BBB"}):
        n += 1
        if n == 50:
            await provider.set_symbols({"BBB"})
        elif n > 50:
            after.append(tick.symbol)
    assert after and set(after) == {"BBB"}


@pytest.mark.asyncio
async def test_set_symbols_respects_the_provider_limit():
    provider = make_provider(speed=math.inf)
    provider.max_stream_symbols = 2
    with pytest.raises(ValueError):
        await provider.set_symbols({"AAA", "BBB", "SPY"})


# ---------- speed ----------

async def run_with_recorded_sleeps(speed, n=200, **kwargs):
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    provider = make_provider(speed=speed, sleep=fake_sleep, **kwargs)
    stamps = []
    async for tick in provider.stream({"AAA"}):
        stamps.append(tick.ts)
        if len(stamps) == n:
            break
    return stamps, sleeps


@pytest.mark.asyncio
async def test_speed_scales_the_waiting_time():
    stamps, sleeps_1x = await run_with_recorded_sleeps(1.0)
    _, sleeps_60x = await run_with_recorded_sleeps(60.0)
    data_span = (stamps[-1] - stamps[0]).total_seconds()
    assert sum(sleeps_1x) == pytest.approx(data_span, rel=1e-6)
    assert sum(sleeps_60x) == pytest.approx(data_span / 60, rel=1e-6)


@pytest.mark.asyncio
async def test_infinite_speed_never_waits():
    _, sleeps = await run_with_recorded_sleeps(math.inf)
    assert sum(sleeps) == 0


@pytest.mark.parametrize("speed", [0, -1, math.nan])
def test_speed_must_be_positive(speed):
    with pytest.raises(ValueError):
        make_provider(speed=speed)


# ---------- loop (demo mode runs for as long as the app is open) ----------

@pytest.mark.asyncio
async def test_loop_restarts_on_a_later_day_and_time_keeps_moving_forward():
    provider = make_provider(speed=math.inf, loop=True)
    ticks = []
    async for t in provider.stream({"AAA"}):
        ticks.append(t)
        if len(ticks) > 2 * provider.tick_count("AAA") + 5:
            break
    stamps = [t.ts for t in ticks]
    assert stamps == sorted(stamps)
    assert ticks[-1].ts.date() > ticks[0].ts.date()
    # the loop repeats the same price path on the following day
    n = provider.tick_count("AAA")
    assert ticks[n].price == ticks[0].price


@pytest.mark.asyncio
async def test_without_loop_the_stream_ends():
    provider = make_provider(speed=math.inf)
    ticks = [t async for t in provider.stream({"AAA"})]
    assert len(ticks) == provider.tick_count("AAA")


# ---------- the generators ----------

def test_generators_are_deterministic_for_a_seed():
    a = generate_ticks(["AAA"], DAY, seed=1, start_prices={"AAA": 100.0})
    b = generate_ticks(["AAA"], DAY, seed=1, start_prices={"AAA": 100.0})
    c = generate_ticks(["AAA"], DAY, seed=2, start_prices={"AAA": 100.0})
    assert a == b and a != c
    assert generate_daily_bars("AAA", DAY, 30, seed=1) == generate_daily_bars("AAA", DAY, 30, seed=1)


def test_generated_ticks_cover_the_regular_session_in_new_york_time():
    ticks = generate_ticks(["AAA"], DAY, seed=1, start_prices={"AAA": 100.0})
    first, last = ticks[0].ts.astimezone(NY), ticks[-1].ts.astimezone(NY)
    assert first.date() == last.date() == DAY
    assert (first.hour, first.minute) >= (9, 30) and (last.hour, last.minute) <= (16, 0)
    assert all(t.ts.tzinfo is not None for t in ticks)


def test_generated_history_is_weekdays_only_and_ends_before_the_replay_day():
    bars = generate_daily_bars("AAA", DAY, 300, seed=1)
    assert len(bars) == 300
    assert all(b.ts.weekday() < 5 for b in bars)
    assert bars[-1].ts.date() < DAY


@pytest.mark.asyncio
async def test_first_tick_continues_from_the_last_historical_close():
    provider = make_provider(speed=math.inf)
    history = await provider.get_daily_bars("AAA", DAY - timedelta(days=10), DAY)
    first = await anext(provider.stream({"AAA"}))
    assert abs(first.price / history[-1].close - 1) < 0.02
