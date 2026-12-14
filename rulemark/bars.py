"""Build 1-minute bars from ticks.

The server builds the current candle itself, tick by tick, so the chart can
move on every trade instead of waiting for the vendor's minute bar.
"""
from collections.abc import Iterable
from datetime import datetime

from rulemark.providers.base import Bar, Tick


def _minute(ts: datetime) -> datetime:
    # Whole-minute UTC offsets only (true for New York and UTC), so flooring
    # the local time and flooring the UTC time give the same minute.
    return ts.replace(second=0, microsecond=0)


class MinuteBarBuilder:
    """Accumulates one symbol's ticks into minute bars, in time order."""

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        self._minute: datetime | None = None
        self._open = self._high = self._low = self._close = 0.0
        self._volume = 0.0

    @property
    def current(self) -> Bar | None:
        """The candle still being built (None before the first tick)."""
        if self._minute is None:
            return None
        return Bar(self.symbol, self._minute, self._open, self._high, self._low,
                   self._close, self._volume)

    def update(self, tick: Tick) -> Bar | None:
        """Add a tick. Returns the finished bar when this tick opens a new minute."""
        if tick.symbol != self.symbol:
            raise ValueError(f"builder is for {self.symbol}, got a tick for {tick.symbol}")
        minute = _minute(tick.ts)
        if self._minute is not None and minute < self._minute:
            raise ValueError("tick is older than the current bar")

        finished = None
        if self._minute is None or minute > self._minute:
            finished = self.current
            self._minute = minute
            self._open = self._high = self._low = tick.price
            self._volume = 0.0
        else:
            self._high = max(self._high, tick.price)
            self._low = min(self._low, tick.price)
        self._close = tick.price
        self._volume += tick.size
        return finished


def build_minute_bars(ticks: Iterable[Tick]) -> list[Bar]:
    """All minute bars of one symbol's ticks, including the last (open) one."""
    ticks = list(ticks)
    if not ticks:
        return []
    builder = MinuteBarBuilder(ticks[0].symbol)
    bars = [bar for t in ticks if (bar := builder.update(t)) is not None]
    bars.append(builder.current)
    return bars
