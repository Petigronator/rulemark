"""Demo market: invented companies, an invented index, endless simulated days.

PUBLIC-REPO RULE: nothing here is real market data. Every ticker is fictional,
every price comes from a seeded random generator, and the UI says so on screen.

Why this is not just `ReplayProvider(loop=True)`: looping replays the SAME day
again, so each new day would start back at the level the first day started at (a
visible jump). The demo instead generates a fresh session for every simulated day,
starting where the previous one ended, so history, metrics and charts stay
continuous for as long as the app runs.
"""
import asyncio
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from rulemark.bars import build_minute_bars
from rulemark.providers.base import Bar, Tick
from rulemark.providers.replay import (
    ReplayProvider,
    generate_daily_bars,
    generate_ticks,
)

DEMO_START_DAY = date(2026, 1, 5)  # a Monday; a fixed, simulated date (deterministic)
DEMO_INDEX = "DMKX"
DEMO_INDEX_NAME = "Demo Market Index"
INDEX_VOLATILITY = 0.009  # calmer than the stocks, like a real broad index


@dataclass(frozen=True)
class DemoStock:
    symbol: str
    name: str
    beta: float  # how strongly it follows the index
    idio_vol: float  # its own daily volatility on top of that


# Fictional companies. Tickers were chosen to look unlike well-known real ones, but
# no external check was made, hence the "simulated" label everywhere in the UI.
DEMO_STOCKS = (
    DemoStock("ARVO", "Arvo Systems", 1.35, 0.011),
    DemoStock("BLTX", "Boltix Energy", 0.65, 0.008),
    DemoStock("CRYN", "Cryon Biotech", 1.10, 0.016),
    DemoStock("DLMR", "Dalmar Foods", 0.45, 0.006),
    DemoStock("EMBR", "Ember Motors", 1.70, 0.014),
    DemoStock("FJRD", "Fjord Logistics", 0.90, 0.009),
)
DEMO_SYMBOLS = tuple(s.symbol for s in DEMO_STOCKS) + (DEMO_INDEX,)
DEMO_NAMES = {s.symbol: s.name for s in DEMO_STOCKS} | {DEMO_INDEX: DEMO_INDEX_NAME}

STOCK_DROP_PROB_DAILY = 0.02  # history: roughly 5 sharp falls a year per stock
INDEX_DROP_PROB_DAILY = 0.005
LIVE_STOCK_DROP_PROB = 0.06  # per simulated day, so something interesting happens soon
LIVE_CRASH_PROB = 0.04  # whole-market bad day


class Pacer:
    """An async 'sleep' that follows a schedule instead of sleeping each gap.

    Sleeping gap/speed after every tick adds up the timer's overshoot (Windows
    timers are ~15 ms coarse, a tick gap here is ~12 ms), so the replay would run
    far slower than asked. The pacer tracks total simulated time and compares it
    with the wall clock, so late ticks are caught up and early ones wait.
    """

    def __init__(
        self,
        speed: float,
        warmup_seconds: float = 0.0,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not speed > 0:
            raise ValueError("speed must be positive")
        self._speed = speed
        self._warmup = warmup_seconds
        self._clock = clock
        self._sleep = sleep
        self._t0 = clock()
        self._sim = 0.0

    async def __call__(self, sim_seconds: float) -> None:
        self._sim += sim_seconds
        wait = 0.0
        if math.isfinite(self._speed):
            due = max(0.0, self._sim - self._warmup) / self._speed
            wait = due - (self._clock() - self._t0)
        # Always yield to the event loop, so the web server keeps breathing.
        await self._sleep(wait if wait > 0.002 else 0.0)


def _next_weekday(day: date) -> date:
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


class DemoProvider:
    name = "demo-simulated"
    is_realtime = False
    licence = "redistribution"  # invented data: nothing to protect
    max_stream_symbols = 1000

    def __init__(
        self,
        seed: int = 7,
        speed: float = 60.0,
        *,
        start_day: date = DEMO_START_DAY,
        history_days: int = 300,
        warmup_minutes: float = 0.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """speed: simulated seconds per real second (60 = a market minute per second).
        warmup_minutes: this much of the first session is delivered instantly, so
        the chart is not empty when the app opens."""
        self.seed = seed
        self.speed = speed
        self.start_day = start_day
        self.warmup_seconds = warmup_minutes * 60.0
        self._sleep = sleep
        self._clock = clock
        self._symbols: set[str] = set(DEMO_SYMBOLS)

        index_bars = generate_daily_bars(
            DEMO_INDEX, start_day, history_days, seed,
            volatility=INDEX_VOLATILITY, drop_prob=INDEX_DROP_PROB_DAILY,
        )
        self._daily: dict[str, list[Bar]] = {DEMO_INDEX: index_bars}
        for stock in DEMO_STOCKS:
            self._daily[stock.symbol] = generate_daily_bars(
                stock.symbol, start_day, history_days, seed,
                volatility=stock.idio_vol, market=index_bars, beta=stock.beta,
                drop_prob=STOCK_DROP_PROB_DAILY,
            )
        self._last_close = {s: bars[-1].close for s, bars in self._daily.items()}

    # ----- one simulated session -----

    def _plan_day(self, i: int, start_prices: dict[str, float]) -> list[Tick]:
        """Ticks of the i-th live day. Seeds depend on (seed, i): same demo every run."""
        rng = np.random.default_rng([self.seed, 7919, i])
        crash = -abs(rng.normal(0.03, 0.01)) if rng.random() < LIVE_CRASH_PROB else 0.0
        drift = {DEMO_INDEX: crash}
        # Expected size of a drop is ~4.5%; a small positive drift offsets it on
        # average so prices do not decay forever.
        recovery = LIVE_STOCK_DROP_PROB * 0.045
        for stock in DEMO_STOCKS:
            hit = rng.random() < LIVE_STOCK_DROP_PROB
            shock = -max(0.02, abs(rng.normal(0.045, 0.015))) if hit else 0.0
            drift[stock.symbol] = shock + stock.beta * crash + recovery
        vols = {s.symbol: s.idio_vol for s in DEMO_STOCKS} | {DEMO_INDEX: INDEX_VOLATILITY}
        return generate_ticks(
            DEMO_SYMBOLS, self._day_for(i), self.seed + 1000 * (i + 1), start_prices,
            index=DEMO_INDEX, betas={s.symbol: s.beta for s in DEMO_STOCKS},
            volatility=vols, drift=drift,
        )

    def _day_for(self, i: int) -> date:
        day = self.start_day
        for _ in range(i):
            day = _next_weekday(day)
        return day

    # ----- MarketDataProvider -----

    async def get_daily_bars(self, symbol: str, start: date, end: date) -> list[Bar]:
        return [b for b in self._daily.get(symbol, []) if start <= b.ts.date() <= end]

    async def get_intraday_bars(self, symbol: str, day: date) -> list[Bar]:
        if day != self.start_day or symbol not in self._daily:
            return []  # later days are only known once they are streamed
        ticks = self._plan_day(0, dict(self._last_close))
        return build_minute_bars([t for t in ticks if t.symbol == symbol])

    async def set_symbols(self, symbols: set[str]) -> None:
        self._symbols = set(symbols)

    async def stream(self, symbols: set[str]) -> AsyncIterator[Tick]:
        await self.set_symbols(symbols)
        prices = dict(self._last_close)
        i = 0
        while True:
            day_ticks = self._plan_day(i, prices)
            for tick in day_ticks:
                prices[tick.symbol] = tick.price  # becomes tomorrow's starting level
            # Warm-up applies to the very first session only.
            pacer = Pacer(
                self.speed, self.warmup_seconds if i == 0 else 0.0,
                clock=self._clock, sleep=self._sleep,
            )
            # speed=1.0 here: the pacer already divides by the real speed.
            replay = ReplayProvider(day_ticks, speed=1.0, sleep=pacer)
            async for tick in replay.stream(self._symbols):
                yield tick
            i += 1

