"""The synthetic generator can now produce a market with structure (demo mode).

Before: every symbol was an independent random walk, so beta against the index was
~0 for everything and nothing ever dropped more than a few percent. A demo with
those numbers shows a flat, uninteresting dashboard. These tests pin the new
options (index with betas, occasional large drop days, per-session drift) and next
to each one the old behaviour, so the difference is visible and cannot regress.
"""
from datetime import date

import numpy as np
import pandas as pd

from rulemark import metrics
from rulemark.bars import build_minute_bars
from rulemark.providers.replay import generate_daily_bars, generate_ticks

DAY = date(2026, 1, 5)


def _beta_of(stock_bars, index_bars) -> float:
    s = pd.Series([b.close for b in stock_bars], [b.ts.date() for b in stock_bars])
    m = pd.Series([b.close for b in index_bars], [b.ts.date() for b in index_bars])
    return metrics.beta(s, m, window=None)


def test_history_beta_follows_the_requested_beta_not_zero():
    index = generate_daily_bars("IDX", DAY, 2000, seed=1, volatility=0.010)
    independent = generate_daily_bars("STK", DAY, 2000, seed=1)  # the old behaviour
    linked = generate_daily_bars(
        "STK", DAY, 2000, seed=1, volatility=0.010, market=index, beta=1.5
    )
    assert abs(_beta_of(independent, index)) < 0.2  # wrong way: unrelated to the index
    assert 1.3 < _beta_of(linked, index) < 1.7  # right way: close to the requested 1.5


def test_drop_days_appear_only_when_asked_for():
    def big_drops(bars):
        closes = np.array([b.close for b in bars])
        return int((closes[1:] / closes[:-1] - 1 <= -0.04).sum())

    plain = generate_daily_bars("STK", DAY, 2000, seed=3)
    with_drops = generate_daily_bars("STK", DAY, 2000, seed=3, drop_prob=0.05)
    assert big_drops(plain) <= 25  # 4% is ~2.7 sigma of a 1.5% day
    assert big_drops(with_drops) >= 40  # about 5% of 2000 days are shocks of ~5%


def test_intraday_moves_follow_the_index_when_a_beta_is_given():
    prices = {"IDX": 100.0, "STK": 100.0}

    def minute_return_corr(**kwargs):
        ticks = generate_ticks(["IDX", "STK"], DAY, seed=4, start_prices=prices, **kwargs)
        closes = {
            s: np.array([b.close for b in build_minute_bars([t for t in ticks if t.symbol == s])])
            for s in prices
        }
        r = {s: np.diff(np.log(c)) for s, c in closes.items()}
        return float(np.corrcoef(r["IDX"], r["STK"])[0, 1])

    assert abs(minute_return_corr()) < 0.25  # wrong way: independent walks
    assert minute_return_corr(index="IDX", betas={"STK": 1.5}) > 0.45  # right way: linked


def test_session_drift_moves_the_day():
    flat = generate_ticks(["STK"], DAY, seed=5, start_prices={"STK": 100.0})
    crash = generate_ticks(
        ["STK"], DAY, seed=5, start_prices={"STK": 100.0}, drift={"STK": -0.30}
    )
    assert flat[-1].price > 85  # an ordinary day moves a few percent at most
    assert crash[-1].price < 80  # a -30% log drift is unmistakable
