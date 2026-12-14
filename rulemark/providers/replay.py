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
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Iterable,
    Mapping,
    Sequence,
)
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


def _market_log_returns(market: Sequence[Bar]) -> np.ndarray:
    """Daily log returns of an index, the first one measured from its start price."""
    closes = np.array([_start_price(market[0].symbol)] + [b.close for b in market])
    return np.diff(np.log(closes))


def generate_daily_bars(
    symbol: str,
    end_day: date,
    n_days: int,
    seed: int,
    *,
    volatility: float = DAILY_VOLATILITY,
    market: Sequence[Bar] | None = None,
    beta: float = 0.0,
    drop_prob: float = 0.0,
) -> list[Bar]:
    """`n_days` seeded daily bars on weekdays before `end_day`.

    Defaults give an independent random walk. Options for a more lifelike market:
    market/beta: the day's log return also contains beta times the index's return
    (`market` = the index's bars for the same days), so beta against it is ~`beta`.
    drop_prob: chance per day of an extra shock of about -5% (a "bad day"), drawn
    from its own random stream so the ordinary path is the same with or without it.
    """
    rng = _rng(seed, symbol)
    log_returns = rng.normal(0.0004, volatility, n_days)
    if market is not None:
        if len(market) != n_days:
            raise ValueError("market must have one bar per generated day")
        log_returns = log_returns + beta * _market_log_returns(market)
    if drop_prob > 0:
        shock_rng = _rng(seed + 2, symbol)
        is_drop = shock_rng.random(n_days) < drop_prob
        size = np.clip(np.abs(shock_rng.normal(0.05, 0.015, n_days)), 0.02, None)
        log_returns = log_returns - np.where(is_drop, size, 0.0)
    closes = _start_price(symbol) * np.exp(np.cumsum(log_returns))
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


def _session_draws(symbol: str, seed: int, volatility: float, n: int):
    """Offsets, per-tick log steps and sizes of one symbol's session.

    The draw order is fixed (offsets, steps, sizes) so that an index's own steps
    can be re-derived by the stocks that follow it.
    """
    rng = _rng(seed + 1, symbol)  # +1: different stream than the daily bars
    offsets = np.sort(rng.uniform(0, SESSION_SECONDS, n))
    # Per-tick volatility chosen so a whole session moves about one daily sigma.
    steps = rng.normal(0, volatility / math.sqrt(n), n)
    sizes = rng.integers(1, 500, n)
    return offsets, steps, sizes


def generate_ticks(
    symbols: Iterable[str],
    day: date,
    seed: int,
    start_prices: dict[str, float],
    *,
    index: str | None = None,
    betas: Mapping[str, float] | None = None,
    volatility: Mapping[str, float] | None = None,
    drift: Mapping[str, float] | None = None,
) -> list[Tick]:
    """One regular session (09:30-16:00 New York) of seeded ticks, sorted by time.

    Defaults: independent random walks. Options (all per symbol):
    index/betas: each stock's log price also contains beta times the index's log
    price path, read at the stock's own tick times (so the link holds in clock
    time, not tick count: matching ticks by order number drifts apart by minutes).
    volatility: that symbol's daily sigma, instead of the default.
    drift: total log move added over the session, growing evenly with time.
    """
    session_start = datetime.combine(day, SESSION_OPEN, tzinfo=NY)
    n = int(SESSION_SECONDS / MEAN_TICK_GAP_SECONDS)
    vol = lambda s: (volatility or {}).get(s, DAILY_VOLATILITY)
    index_path = None
    if index is not None:
        idx_offsets, idx_steps, _ = _session_draws(index, seed, vol(index), n)
        index_path = (idx_offsets, np.cumsum(idx_steps))
    ticks: list[Tick] = []
    for symbol in symbols:
        offsets, steps, sizes = _session_draws(symbol, seed, vol(symbol), n)
        log_path = np.cumsum(steps)
        if index_path is not None and symbol != index:
            log_path = log_path + (betas or {}).get(symbol, 0.0) * np.interp(
                offsets, index_path[0], index_path[1]
            )
        log_path = log_path + (drift or {}).get(symbol, 0.0) * offsets / SESSION_SECONDS
        prices = start_prices[symbol] * np.exp(log_path)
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
