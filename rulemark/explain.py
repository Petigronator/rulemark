"""The numbers behind each metric, for the "how is this calculated?" panel.

Product rule: every figure on screen can be traced. For each metric this returns
its value plus the exact inputs of the formula, taken from the same series the
engine used (`live_series`). Formula wording and labels live in the front end, in
both languages; the server only sends keys and numbers.
"""
import math

import numpy as np
import pandas as pd

from rulemark import metrics
from rulemark.market_state import MarketState
from rulemark.metrics import InsufficientData
from rulemark.metrics_engine import MetricsEngine, live_series


def _missing(available: int, needed: int) -> dict:
    return {"value": None, "inputs": {"available": available, "needed": needed}}


def _volatility(closes: list[float], window: int) -> dict:
    available = max(0, len(closes) - 1)
    if available < window:
        return _missing(available, window)
    r = metrics.log_returns(closes)[-window:]
    stdev = float(np.std(r, ddof=1))
    return {
        "value": metrics.annualized_volatility(closes, window),
        "inputs": {
            "returns_used": window,
            "first_close": closes[-(window + 1)],
            "last_close": closes[-1],
            "stdev_daily": stdev,
            "annualisation": math.sqrt(metrics.TRADING_DAYS),
        },
    }


def _max_drawdown(dates: list, closes: list[float]) -> dict:
    window = metrics.DRAWDOWN_WINDOW
    p = np.asarray(closes[-window:], dtype=float)
    d = dates[-window:]
    if p.size == 0:
        return _missing(0, 1)
    peak_so_far = np.maximum.accumulate(p)
    ratio = p / peak_so_far - 1
    t = int(np.argmin(ratio))
    peak_idx = int(np.argmax(p[: t + 1]))
    return {
        "value": metrics.max_drawdown(closes),
        "inputs": {
            "window_days": int(p.size),
            "peak_price": float(p[peak_idx]),
            "peak_date": d[peak_idx].isoformat(),
            "trough_price": float(p[t]),
            "trough_date": d[t].isoformat(),
        },
    }


def _beta(stock: MarketState, market: MarketState | None) -> dict:
    if market is None:
        return _missing(0, 3)
    s_dates, _, _, s_closes = live_series(stock)
    m_dates, _, _, m_closes = live_series(market)
    both = pd.concat(
        {"s": pd.Series(s_closes, s_dates), "m": pd.Series(m_closes, m_dates)},
        axis=1, join="inner",
    ).dropna()
    if len(both) < 3:
        return _missing(len(both), 3)
    rs = metrics.simple_returns(both["s"].to_numpy())[-metrics.DRAWDOWN_WINDOW:]
    rm = metrics.simple_returns(both["m"].to_numpy())[-metrics.DRAWDOWN_WINDOW:]
    try:
        value = metrics.beta_from_returns(rs, rm)
    except InsufficientData:
        return _missing(len(rs), 3)
    return {
        "value": value,
        "inputs": {
            "returns_used": int(rs.size),
            "covariance": float(np.cov(rs, rm, ddof=1)[0, 1]),
            "market_variance": float(np.var(rm, ddof=1)),
        },
    }


def _atr(highs, lows, closes) -> dict:
    period = metrics.ATR_PERIOD
    if len(closes) < period:
        return _missing(len(closes), period)
    value = metrics.atr(highs, lows, closes, period)
    return {
        "value": value / closes[-1],
        "inputs": {
            "period": period,
            "atr": value,
            "price": closes[-1],
            "today_true_range": float(metrics.true_range(highs, lows, closes)[-1]),
        },
    }


def explain(state: MarketState, market: MarketState | None, engine: MetricsEngine) -> dict:
    """metric key -> {"value": float | None, "inputs": {name: number or text}}."""
    dates, highs, lows, closes = live_series(state)
    out = {f"vol_{w}": _volatility(closes, w) for w in engine.windows}
    out["max_drawdown"] = _max_drawdown(dates, closes) if closes else _missing(0, 1)
    live = state.last_price is not None
    if live:
        high = state.intraday.high
        out["intraday_drawdown"] = {
            "value": state.intraday.current,
            "inputs": {"price": state.last_price, "high_today": high},
        }
        out["intraday_max_drawdown"] = {
            "value": state.intraday.max_drawdown,
            "inputs": {"price": state.last_price, "high_today": high,
                       "ticks_today": state.tick_count},
        }
    else:  # before the first trade of the session there is nothing to measure yet
        for key in ("intraday_drawdown", "intraday_max_drawdown"):
            out[key] = {"value": 0.0, "inputs": {"price": closes[-1] if closes else None,
                                                 "high_today": closes[-1] if closes else None}}
    out["beta"] = _beta(state, market)
    out["atr_pct"] = _atr(highs, lows, closes)
    return out
