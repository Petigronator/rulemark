"""ReplayProvider: plays historical or generated ticks back at a chosen speed.

It lets the whole app run with no API keys and outside market hours (demo
mode), and gives the tests a deterministic data source.

`ReplayProvider.synthetic(...)` builds a seeded random-walk market: a daily
history (so the metrics have a year of context) plus one trading day of ticks
that continues from the last historical close. The data is invented, so it is
labelled as such and carries a redistributable licence.
"""
import asyncio
import itertools
import math
import zlib
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np

from rulemark.bars import build_minute_bars
from rulemark.providers.base import Bar, Tick

NY = ZoneInfo("America/New_York")
SESSION_OPEN = time(9, 30)
SESSION_SECONDS = 6.5 * 3600
DAILY_VOLATILITY = 0.015  # typical daily move of the generated stocks
MEAN_TICK_GAP_SECONDS = 5.0


def _rng(seed: int, symbol: str) -> np.random.Generator:
    # crc32, not hash(): Python's str hash changes between runs.
    return np.random.default_rng([seed, zlib.crc32(symbol.encode())])


def _start_price(symbol: str) -> float:
    return 40.0 + zlib.crc32(symbol.encode()) % 300


def _previous_weekdays(end: date, n: int) -> list[date]:
    """The `n` weekdays strictly before `end`, oldest first."""
    days: list[date] = []
    d = end
    while len(days) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    return days[::-1]


def generate_daily_bars(symbol: str, end_day: date, n_days: int, seed: int) -> list[Bar]:
    """`n_days` seeded daily bars on weekdays before `end_day`."""
    rng = _rng(seed, symbol)
    closes = _start_price(symbol) * np.exp(
        np.cumsum(rng.normal(0.0004, DAILY_VOLATILITY, n_days))
    )
    bars = []
    prev_close = _start_price(symbol)
    for day, close in zip(_previous_weekdays(end_day, n_days), closes, strict=True):
        close = round(float(close), 2)
        open_ = round(prev_close * (1 + rng.normal(0, 0.004)), 2)
        high = round(max(open_, close) * (1 + abs(rng.normal(0, 0.004))), 2)
        low = round(min(open_, close) * (1 - abs(rng.normal(0, 0.004))), 2)
        bars.append(
            Bar(symbol, datetime.combine(day, time(0), tzinfo=NY), open_, high, low,
                close, float(rng.integers(1_000_000, 5_000_000)))
        )
        prev_close = close
    return bars


def generate_ticks(
    symbols: Iterable[str], day: date, seed: int, start_prices: dict[str, float]
) -> list[Tick]:
    """One regular session (09:30-16:00 New York) of seeded ticks, sorted by time."""
    session_start = datetime.combine(day, SESSION_OPEN, tzinfo=NY)
    ticks: list[Tick] = []
    for symbol in symbols:
        rng = _rng(seed + 1, symbol)  # +1: different stream than the daily bars
        n = int(SESSION_SECONDS / MEAN_TICK_GAP_SECONDS)
        offsets = np.sort(rng.uniform(0, SESSION_SECONDS, n))
        # Per-tick volatility chosen so a whole session moves about one daily sigma.
        steps = rng.normal(0, DAILY_VOLATILITY / math.sqrt(n), n)
        prices = start_prices[symbol] * np.exp(np.cumsum(steps))
        sizes = rng.integers(1, 500, n)
        for off, price, size in zip(offsets, prices, sizes, strict=True):
            ticks.append(
                Tick(symbol, session_start + timedelta(seconds=float(off)),
                     max(round(float(price), 2), 0.01), float(size), "replay")
            )
    ticks.sort(key=lambda t: t.ts)  # stable: keeps per-symbol order on equal stamps
    return ticks


class ReplayProvider:
    name = "replay"
    is_realtime = False
    max_stream_symbols = 1000

    def __init__(
        self,
        ticks: Sequence[Tick],
        daily_bars: Sequence[Bar] = (),
        *,
        speed: float = 1.0,
        loop: bool = False,
        licence: str = "redistribution",
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """speed: 1.0 = real time, 60 = a minute per second, math.inf = no waiting.
        loop: when the data runs out, play it again on the following day(s), so
        time keeps moving forward (demo mode).
        sleep: injectable so tests can run without real waiting.
        """
        if not speed > 0:  # also rejects nan
            raise ValueError("speed must be positive")
        if any(a.ts > b.ts for a, b in itertools.pairwise(ticks)):
            raise ValueError("ticks must be sorted by time")
        self._ticks = list(ticks)
        self._daily = list(daily_bars)
        self._speed = speed
        self._loop = loop
        self._sleep = sleep
        self.licence = licence
        self._symbols: set[str] = set()

    @classmethod
    def synthetic(
        cls, symbols: Sequence[str], day: date, seed: int = 0, history_days: int = 300, **kwargs
    ) -> "ReplayProvider":
        daily = [
            bar for s in symbols for bar in generate_daily_bars(s, day, history_days, seed)
        ]
        last_close = {
            s: next(b.close for b in reversed(daily) if b.symbol == s) for s in symbols
        }
        return cls(generate_ticks(symbols, day, seed, last_close), daily, **kwargs)

    def tick_count(self, symbol: str) -> int:
        return sum(1 for t in self._ticks if t.symbol == symbol)

    async def get_daily_bars(self, symbol: str, start: date, end: date) -> list[Bar]:
        return [
            b for b in self._daily
            if b.symbol == symbol and start <= b.ts.date() <= end
        ]

    async def get_intraday_bars(self, symbol: str, day: date) -> list[Bar]:
        ticks = [
            t for t in self._ticks
            if t.symbol == symbol and t.ts.astimezone(NY).date() == day
        ]
        return build_minute_bars(ticks)

    async def set_symbols(self, symbols: set[str]) -> None:
        if len(symbols) > self.max_stream_symbols:
            raise ValueError(f"at most {self.max_stream_symbols} symbols per stream")
        self._symbols = set(symbols)

    async def stream(self, symbols: set[str]) -> AsyncIterator[Tick]:
        await self.set_symbols(symbols)
        if not self._ticks:
            return
        # One loop pass spans whole days, so a repeat lands on a later date and
        # the clock never runs backwards.
        span = self._ticks[-1].ts - self._ticks[0].ts
        shift = timedelta(days=max(1, math.ceil(span / timedelta(days=1))))
        passes = 0
        last_emitted: datetime | None = None
        while True:
            offset = shift * passes
            last_emitted = None  # no waiting through the overnight gap between passes
            for tick in self._ticks:
                # Read self._symbols per tick (not a copy) so set_symbols works mid-stream.
                if tick.symbol not in self._symbols:
                    continue
                out = tick if passes == 0 else Tick(
                    tick.symbol, tick.ts + offset, tick.price, tick.size, tick.source
                )
                if last_emitted is not None and math.isfinite(self._speed):
                    await self._sleep((out.ts - last_emitted).total_seconds() / self._speed)
                last_emitted = out.ts
                yield out
            if not self._loop:
                return
            passes += 1
