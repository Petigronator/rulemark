"""The provider interface: the one seam between market-data vendors and the app.

Swapping a vendor (or going from a personal feed to a licensed one) must only
mean adding a class that satisfies `MarketDataProvider`.

Timestamps are always timezone-aware. A naive datetime is rejected on
construction, because a silent timezone mix-up would shift every bar.
"""
import math
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol, runtime_checkable


def _check_aware(ts: datetime) -> None:
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")


@dataclass(frozen=True)
class Bar:
    """An OHLCV bar. `ts` is the start of the period it covers."""

    symbol: str
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        _check_aware(self.ts)
        prices = (self.open, self.high, self.low, self.close)
        if not all(math.isfinite(p) and p > 0 for p in prices):
            raise ValueError("bar prices must be positive and finite")
        if self.high < max(self.open, self.close, self.low) or self.low > min(
            self.open, self.close
        ):
            raise ValueError("bar is inconsistent: need low <= open, close <= high")
        if not math.isfinite(self.volume) or self.volume < 0:
            raise ValueError("bar volume must be >= 0")


@dataclass(frozen=True)
class Tick:
    """One trade."""

    symbol: str
    ts: datetime
    price: float
    size: float
    source: str  # provider name, shown to the user as the data label

    def __post_init__(self) -> None:
        _check_aware(self.ts)
        if not (math.isfinite(self.price) and self.price > 0):
            raise ValueError("tick price must be positive and finite")
        if not (math.isfinite(self.size) and self.size >= 0):
            raise ValueError("tick size must be >= 0")


@runtime_checkable
class MarketDataProvider(Protocol):
    name: str  # e.g. "alpaca-iex", "yahoo-delayed", "replay"
    is_realtime: bool
    # "personal-only" feeds must never serve more than one user: the app refuses
    # to start in multi-user mode with one (a terms-of-service guard in code).
    licence: str  # "personal-only" | "redistribution"
    max_stream_symbols: int

    async def get_daily_bars(self, symbol: str, start: date, end: date) -> list[Bar]:
        """Adjusted daily bars, oldest first, `start` and `end` inclusive."""
        ...

    async def get_intraday_bars(self, symbol: str, day: date) -> list[Bar]:
        """1-minute bars of one trading day, oldest first."""
        ...

    def stream(self, symbols: set[str]) -> AsyncIterator[Tick | Bar]:
        """Live items, sorted by time. Implementations reconnect with backoff."""
        ...

    async def set_symbols(self, symbols: set[str]) -> None:
        """Change the subscription of a running stream."""
        ...
