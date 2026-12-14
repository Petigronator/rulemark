"""Risk metrics. Definitions: plan section 5.

Rule: every metric is computed on RETURNS or on ratios to price, never on the
price level. (The 2024 prototype took the standard deviation of prices, which
only says how expensive a stock is, not how risky.)

Live use: to include the current tick, append the latest price to the series of
daily closes. It then acts as today's provisional close.

Bad or missing data raises InsufficientData; nothing here returns a silent nan.
"""
import math

import numpy as np
import pandas as pd

TRADING_DAYS = 252
VOL_WINDOWS = (10, 20, 30, 60)  # default volatility windows, in returns
DRAWDOWN_WINDOW = 252  # default drawdown / beta window, in trading days
ATR_PERIOD = 14


class InsufficientData(ValueError):
    """Not enough (or unusable) data to compute the metric honestly."""


def _as_array(values, name="values") -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be one-dimensional")
    if np.isnan(arr).any():
        # A nan would silently poison every number computed from it.
        raise InsufficientData(f"{name} contains NaN")
    return arr


def _prices(values) -> np.ndarray:
    arr = _as_array(values, "prices")
    if arr.size and (arr <= 0).any():
        raise ValueError("prices must be positive")
    return arr


def log_returns(prices) -> np.ndarray:
    """r_t = ln(P_t / P_{t-1})"""
    p = _prices(prices)
    if p.size < 2:
        raise InsufficientData("need at least 2 prices for a return")
    return np.diff(np.log(p))


def simple_returns(prices) -> np.ndarray:
    """r_t = P_t / P_{t-1} - 1 (used for beta and DROP_COUNT)"""
    p = _prices(prices)
    if p.size < 2:
        raise InsufficientData("need at least 2 prices for a return")
    return p[1:] / p[:-1] - 1


def annualized_volatility(prices, window: int | None = None) -> float:
    """std(log returns, ddof=1) * sqrt(252) over the last `window` returns.

    `window` counts returns, so it needs window + 1 prices. None = use all.
    """
    r = log_returns(prices)
    if window is not None:
        if r.size < window:
            raise InsufficientData(f"need {window} returns, have {r.size}")
        r = r[-window:]
    if r.size < 2:
        raise InsufficientData("need at least 2 returns for a standard deviation")
    return float(np.std(r, ddof=1) * math.sqrt(TRADING_DAYS))


def max_drawdown(prices, window: int | None = DRAWDOWN_WINDOW) -> float:
    """min over t of (P_t / running max P - 1), over the last `window` prices.

    0 or negative; -0.5 means a 50% fall from a peak.
    """
    p = _prices(prices)
    if p.size == 0:
        raise InsufficientData("no prices")
    if window is not None:
        p = p[-window:]
    running_peak = np.maximum.accumulate(p)
    return float(np.min(p / running_peak - 1))


class IntradayDrawdown:
    """Drawdown from today's high, updated in O(1) per tick."""

    def __init__(self) -> None:
        self.high: float | None = None
        self.current = 0.0
        self.max_drawdown = 0.0

    def update(self, price: float) -> float:
        """Feed one tick; returns the current drawdown from today's high."""
        if not price > 0:  # also rejects nan
            raise ValueError("price must be positive")
        if self.high is None or price > self.high:
            self.high = price
        self.current = price / self.high - 1
        self.max_drawdown = min(self.max_drawdown, self.current)
        return self.current


def intraday_drawdown(ticks) -> tuple[float, float]:
    """(current, maximum) drawdown from the day's high over a tick sequence."""
    t = _prices(ticks)
    if t.size == 0:
        raise InsufficientData("no ticks")
    d = IntradayDrawdown()
    for price in t:
        d.update(float(price))
    return d.current, d.max_drawdown


def beta_from_returns(stock_returns, market_returns) -> float:
    """cov(r_s, r_m) / var(r_m), on already-aligned simple returns."""
    rs = _as_array(stock_returns, "stock_returns")
    rm = _as_array(market_returns, "market_returns")
    if rs.size != rm.size:
        raise ValueError("return series must have the same length")
    if rs.size < 2:
        raise InsufficientData("need at least 2 returns for beta")
    var_m = np.var(rm, ddof=1)
    if var_m == 0:
        raise InsufficientData("market variance is zero; beta is undefined")
    return float(np.cov(rs, rm, ddof=1)[0, 1] / var_m)


def beta(stock: pd.Series, market: pd.Series, window: int | None = DRAWDOWN_WINDOW) -> float:
    """Beta from date-indexed price series (SPY is the market in this product).

    Prices are aligned on common dates FIRST (inner join), then returned, so a
    day missing from one series never mixes a 1-day and a 2-day return.
    `window` = number of returns (252 days by default).
    """
    both = pd.concat({"s": stock, "m": market}, axis=1, join="inner").dropna()
    if len(both) < 3:
        raise InsufficientData("fewer than 3 common dates")
    rs = simple_returns(both["s"].to_numpy())
    rm = simple_returns(both["m"].to_numpy())
    if window is not None:
        rs, rm = rs[-window:], rm[-window:]
    return beta_from_returns(rs, rm)


def true_range(high, low, close) -> np.ndarray:
    """TR = max(H-L, |H-C_prev|, |L-C_prev|); on the first day TR = H-L."""
    h, l_, c = (_as_array(x, n) for x, n in ((high, "high"), (low, "low"), (close, "close")))
    if not (h.size == l_.size == c.size):
        raise ValueError("high, low and close must have the same length")
    if h.size == 0:
        raise InsufficientData("no bars")
    tr = h - l_
    c_prev = c[:-1]
    tr[1:] = np.maximum.reduce([tr[1:], np.abs(h[1:] - c_prev), np.abs(l_[1:] - c_prev)])
    return tr


def atr(high, low, close, period: int = ATR_PERIOD) -> float:
    """Wilder's ATR: seed = mean of the first `period` TRs, then
    ATR_t = (ATR_{t-1} * (period - 1) + TR_t) / period."""
    tr = true_range(high, low, close)
    if tr.size < period:
        raise InsufficientData(f"need {period} bars, have {tr.size}")
    value = tr[:period].mean()
    for x in tr[period:]:
        value = (value * (period - 1) + x) / period
    return float(value)


def atr_percent(high, low, close, period: int = ATR_PERIOD) -> float:
    """ATR as a fraction of the latest close."""
    return atr(high, low, close, period) / float(np.asarray(close, dtype=float)[-1])
