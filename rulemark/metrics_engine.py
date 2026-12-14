"""Turns a MarketState into the live metrics of plan section 5.

Live rule: the latest price is today's provisional close. It is appended to the
daily history, then the same functions as the batch calculation (`metrics.py`)
run on that series. So "live" and "batch" differ only in how the series is
assembled, which is what the live = batch test pins down.
"""
from dataclasses import dataclass, field

import pandas as pd

from rulemark import metrics
from rulemark.market_state import MarketState
from rulemark.metrics import InsufficientData


@dataclass(frozen=True)
class Metrics:
    symbol: str
    price: float | None
    # None means "not enough data": never a silent nan.
    volatility: dict[int, float | None] = field(default_factory=dict)  # window -> annualized
    max_drawdown: float | None = None
    intraday_drawdown: float | None = None
    intraday_max_drawdown: float | None = None
    beta: float | None = None
    atr: float | None = None
    atr_pct: float | None = None


def live_series(state: MarketState):
    """Dates, highs, lows and closes with today's provisional bar appended.

    One place builds this series, so the numbers on screen and the numbers in the
    "how is this calculated?" panel can never come from different data.
    """
    live = state.last_price is not None
    dates = state.dates + ([state.session_date] if live else [])
    closes = list(state.closes) + ([state.last_price] if live else [])
    highs = list(state.highs) + ([state.today_high] if live else [])
    lows = list(state.lows) + ([state.today_low] if live else [])
    return dates, highs, lows, closes


def _or_none(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except InsufficientData:
        return None


class MetricsEngine:
    def __init__(self, windows: tuple[int, ...] = metrics.VOL_WINDOWS) -> None:
        self.windows = windows

    def compute(self, state: MarketState, market: MarketState | None = None) -> Metrics:
        """Metrics for `state` right now. `market` (SPY) is needed for beta."""
        live = state.last_price is not None
        _, highs, lows, closes = live_series(state)

        vols = {w: _or_none(metrics.annualized_volatility, closes, w) for w in self.windows}
        atr = _or_none(metrics.atr, highs, lows, closes)
        return Metrics(
            symbol=state.symbol,
            price=closes[-1] if closes else None,
            volatility=vols,
            max_drawdown=_or_none(metrics.max_drawdown, closes),
            intraday_drawdown=state.intraday.current if live else 0.0,
            intraday_max_drawdown=state.intraday.max_drawdown if live else 0.0,
            beta=self._beta(state, market),
            atr=atr,
            atr_pct=None if atr is None else atr / closes[-1],
        )

    @staticmethod
    def _beta(state: MarketState, market: MarketState | None) -> float | None:
        if market is None:
            return None
        return _or_none(metrics.beta, _series(state), _series(market))


def _series(state: MarketState) -> pd.Series:
    """Date-indexed closes, with today's provisional close as the last point."""
    dates, _, _, closes = live_series(state)
    return pd.Series(closes, index=dates, dtype=float)
