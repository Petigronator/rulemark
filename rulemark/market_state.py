"""Per-symbol live state: daily history plus today's running numbers.

Everything the metrics need is kept here and updated in O(1) per tick; the
MetricsEngine reads it and never touches the feed.
"""
from collections.abc import Sequence
from datetime import date
from zoneinfo import ZoneInfo

import numpy as np

from rulemark.bars import MinuteBarBuilder
from rulemark.metrics import IntradayDrawdown
from rulemark.providers.base import Bar, Tick

NY = ZoneInfo("America/New_York")  # the trading day is a New York day


class MarketState:
    def __init__(self, symbol: str, daily_bars: Sequence[Bar] = ()) -> None:
        self.symbol = symbol
        # Completed trading days, oldest first.
        self._dates: list[date] = []
        self._highs: list[float] = []
        self._lows: list[float] = []
        self._closes: list[float] = []
        for bar in sorted(daily_bars, key=lambda b: b.ts):
            self._dates.append(bar.ts.astimezone(NY).date())
            self._highs.append(bar.high)
            self._lows.append(bar.low)
            self._closes.append(bar.close)

        self.session_date: date | None = None
        self.today_open: float | None = None
        self.today_high: float | None = None
        self.today_low: float | None = None
        self.last_price: float | None = None
        self.last_ts = None
        self.tick_count = 0
        self.late_ticks = 0  # out-of-order ticks we refused
        self.intraday = IntradayDrawdown()
        self.candle = MinuteBarBuilder(symbol)

    @property
    def dates(self) -> list[date]:
        return list(self._dates)

    @property
    def closes(self) -> np.ndarray:
        return np.asarray(self._closes, dtype=float)

    @property
    def highs(self) -> np.ndarray:
        return np.asarray(self._highs, dtype=float)

    @property
    def lows(self) -> np.ndarray:
        return np.asarray(self._lows, dtype=float)

    def on_tick(self, tick: Tick) -> Bar | None:
        """Apply one trade. Returns the 1-minute bar this tick completed, if any."""
        if tick.symbol != self.symbol:
            raise ValueError(f"state is for {self.symbol}, got a tick for {tick.symbol}")
        # A tick older than the last one would corrupt the candle and "last price".
        if self.last_ts is not None and tick.ts < self.last_ts:
            self.late_ticks += 1
            return None

        day = tick.ts.astimezone(NY).date()
        if self.session_date is None:
            self._start_session(day)
        elif day > self.session_date:
            self._close_session()
            self._start_session(day)

        if self.today_open is None:
            self.today_open = self.today_high = self.today_low = tick.price
        else:
            self.today_high = max(self.today_high, tick.price)
            self.today_low = min(self.today_low, tick.price)
        self.last_price = tick.price
        self.last_ts = tick.ts
        self.tick_count += 1
        self.intraday.update(tick.price)
        return self.candle.update(tick)

    def _start_session(self, day: date) -> None:
        # A restart mid-day can load a partial daily bar for today. The live
        # numbers replace it, otherwise today would be counted twice.
        while self._dates and self._dates[-1] >= day:
            for column in (self._dates, self._highs, self._lows, self._closes):
                column.pop()
        self.session_date = day
        self.today_open = self.today_high = self.today_low = None
        self.intraday = IntradayDrawdown()
        self.candle = MinuteBarBuilder(self.symbol)

    def _close_session(self) -> None:
        """Fold the finished day into the daily history."""
        if self.today_open is None:
            return
        self._dates.append(self.session_date)
        self._highs.append(self.today_high)
        self._lows.append(self.today_low)
        self._closes.append(self.last_price)
