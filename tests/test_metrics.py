"""Metric definitions: plan section 5. Known-input/known-output table: after section 8.

Core rule: every metric works on RETURNS or ratios to price, never on the price
level (the 2024 prototype computed std of prices, which only measures how
expensive the stock is).
"""
import math

import numpy as np
import pandas as pd
import pytest

from rulemark import metrics
from rulemark.metrics import InsufficientData

# ---------- regression: the prototype bug ----------

def test_regression_volatility_is_on_returns_not_prices():
    ramp = np.linspace(100, 200, 101)  # steadily rising 100 -> 200
    prototype_number = ramp.std()  # what the old app showed
    assert prototype_number == pytest.approx(29, abs=0.5)

    vol = metrics.annualized_volatility(ramp)
    # Price-level std is ~29; a return-based figure for this calm series is tiny.
    assert vol < 0.05
    assert vol != pytest.approx(prototype_number, abs=1)


def test_steady_rise_is_not_riskier_than_a_choppy_series():
    ramp = np.linspace(100, 200, 101)
    # Alternating +1% / -1% moves around the same level: genuinely choppy.
    choppy = [100.0]
    for i in range(100):
        choppy.append(choppy[-1] * (1.01 if i % 2 == 0 else 0.99))
    assert metrics.annualized_volatility(ramp) < metrics.annualized_volatility(choppy)


def test_constant_percentage_growth_has_zero_volatility():
    geometric = 100 * 1.007 ** np.arange(101)  # also ends near 200
    assert metrics.annualized_volatility(geometric) == pytest.approx(0, abs=1e-9)


# ---------- scale independence ----------

def test_scale_independence():
    prices = [100, 120, 90, 130, 65, 70, 80, 75]
    scaled = [p * 10 for p in prices]
    assert metrics.annualized_volatility(scaled) == pytest.approx(
        metrics.annualized_volatility(prices), rel=1e-12)
    assert metrics.max_drawdown(scaled) == pytest.approx(metrics.max_drawdown(prices), rel=1e-12)

    idx = pd.date_range("2026-01-01", periods=len(prices), freq="B")
    market = pd.Series([50, 51, 49, 52, 50, 53, 54, 52], index=idx, dtype=float)
    s = pd.Series(prices, index=idx, dtype=float)
    assert metrics.beta(s * 10, market * 10) == pytest.approx(metrics.beta(s, market), rel=1e-12)


# ---------- volatility ----------

def test_constant_price_has_zero_volatility_and_drawdown():
    assert metrics.annualized_volatility([50] * 30) == 0
    assert metrics.max_drawdown([50] * 30) == 0


def test_volatility_hand_computed():
    # log returns 0.0953102, -0.1053605; std(ddof=1)=0.1418958; *sqrt(252)
    assert metrics.log_returns([100, 110, 99]) == pytest.approx([0.0953102, -0.1053605], abs=1e-6)
    assert metrics.annualized_volatility([100, 110, 99]) == pytest.approx(2.25253, abs=1e-4)


def test_volatility_window_uses_last_n_returns():
    prices = [100, 150, 100, 101, 100, 101, 100]  # wild start, calm end
    full = metrics.annualized_volatility(prices)
    last3 = metrics.annualized_volatility(prices, window=3)  # last 3 returns = last 4 prices
    expected = metrics.annualized_volatility(prices[-4:])
    assert last3 == pytest.approx(expected)
    assert last3 < full


def test_default_windows():
    assert metrics.VOL_WINDOWS == (10, 20, 30, 60)
    assert metrics.DRAWDOWN_WINDOW == 252
    assert metrics.ATR_PERIOD == 14


# ---------- max drawdown ----------

def test_max_drawdown():
    assert metrics.max_drawdown([100, 120, 90, 130, 65]) == pytest.approx(-0.5)


def test_max_drawdown_rising_series_is_zero():
    assert metrics.max_drawdown([1, 2, 3, 4]) == 0


def test_max_drawdown_window_uses_last_n_prices():
    prices = [100, 10, 50, 60, 55]  # the crash to 10 is outside a 3-price window
    assert metrics.max_drawdown(prices, window=3) == pytest.approx(55 / 60 - 1)


# ---------- intraday drawdown ----------

def test_intraday_drawdown_ticks():
    current, worst = metrics.intraday_drawdown([10, 12, 9, 11])
    assert current == pytest.approx(-0.08333, abs=1e-5)
    assert worst == pytest.approx(-0.25)


def test_intraday_drawdown_is_incremental_per_tick():
    d = metrics.IntradayDrawdown()
    seen = [d.update(p) for p in [10, 12, 9, 11]]
    assert seen[-1] == pytest.approx(-0.08333, abs=1e-5)
    assert d.high == 12
    assert d.max_drawdown == pytest.approx(-0.25)


# ---------- beta ----------

def test_beta_from_returns():
    rm = np.array([0.01, -0.02, 0.015, 0.005, -0.01])
    assert metrics.beta_from_returns(2 * rm, rm) == pytest.approx(2.0)
    assert metrics.beta_from_returns(rm + 0.001, rm) == pytest.approx(1.0)


def test_beta_from_prices_matches_returns():
    idx = pd.date_range("2026-01-01", periods=6, freq="B")
    market = pd.Series([100, 101, 99, 102, 103, 101], index=idx, dtype=float)
    rm = market.pct_change().dropna().to_numpy()
    stock = pd.Series(100 * np.cumprod(np.r_[1, 1 + 2 * rm]), index=idx)  # simple returns = 2x market
    assert metrics.beta(stock, market) == pytest.approx(2.0)


def test_beta_aligns_dates_keeps_only_common_days():
    idx = pd.date_range("2026-01-01", periods=7, freq="B")
    market = pd.Series([100, 102, 101, 104, 103, 106, 105], index=idx, dtype=float)
    # On the shared days the stock is exactly 3x the market price, so beta is 1.
    # The stock is missing one day that the market has.
    stock = (market * 3).drop(idx[3])
    assert metrics.beta(stock, market) == pytest.approx(1.0)
    # Same as computing it by hand on the shared days only.
    common = market.drop(idx[3])
    assert metrics.beta(stock, market) == pytest.approx(metrics.beta(common * 3, common))


def test_beta_needs_overlap_and_market_variance():
    idx = pd.date_range("2026-01-01", periods=5, freq="B")
    flat = pd.Series([100.0] * 5, index=idx)
    moving = pd.Series([100, 101, 99, 100, 102], index=idx, dtype=float)
    with pytest.raises(InsufficientData):
        metrics.beta(moving, flat)  # market variance 0: division by zero
    other = pd.Series([1.0, 2.0, 3.0], index=pd.date_range("2030-01-01", periods=3))
    with pytest.raises(InsufficientData):
        metrics.beta(moving, other)  # no common dates


# ---------- ATR ----------

def test_true_range_and_atr_wilder_n2():
    high = [10, 11, 12]
    low = [8, 9, 9.5]
    close = [9, 10, 11]
    assert metrics.true_range(high, low, close) == pytest.approx([2, 2, 2.5])
    # seed = mean of first 2 TR = 2; then (2*(2-1) + 2.5)/2 = 2.25
    assert metrics.atr(high, low, close, period=2) == pytest.approx(2.25)


def test_atr_percent():
    high, low, close = [10, 11, 12], [8, 9, 9.5], [9, 10, 11]
    assert metrics.atr_percent(high, low, close, period=2) == pytest.approx(2.25 / 11)


def test_true_range_uses_gap_from_previous_close():
    # Gap up: today's range is 1, but the move from yesterday's close is 5.
    assert metrics.true_range([10, 16], [9, 15], [10, 15.5]) == pytest.approx([1, 6])


# ---------- edge cases: clear errors, never a silent nan ----------

@pytest.mark.parametrize("bad", [[], [100], [100, 101]])
def test_volatility_insufficient_history(bad):
    with pytest.raises(InsufficientData):
        metrics.annualized_volatility(bad)


def test_volatility_window_larger_than_history():
    with pytest.raises(InsufficientData):
        metrics.annualized_volatility([100, 101, 102, 103], window=10)


def test_nan_input_is_rejected_not_propagated():
    with pytest.raises(InsufficientData):
        metrics.annualized_volatility([100, float("nan"), 102, 103])
    with pytest.raises(InsufficientData):
        metrics.max_drawdown([100, float("nan"), 90])


def test_empty_inputs():
    with pytest.raises(InsufficientData):
        metrics.max_drawdown([])
    with pytest.raises(InsufficientData):
        metrics.intraday_drawdown([])
    with pytest.raises(InsufficientData):
        metrics.atr([], [], [], period=2)


def test_atr_needs_period_bars():
    with pytest.raises(InsufficientData):
        metrics.atr([10, 11], [8, 9], [9, 10], period=3)


def test_non_positive_price_is_an_error():
    with pytest.raises(ValueError):
        metrics.log_returns([100, 0, 50])


def test_results_are_never_nan():
    for value in (
        metrics.annualized_volatility([50] * 30),
        metrics.max_drawdown([50] * 30),
    ):
        assert not math.isnan(value)
