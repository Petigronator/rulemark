"""'How is this calculated?': the inputs shown on screen must reproduce the value shown.

Each test rebuilds the result by hand from the displayed inputs (the right way) and
compares it with the engine's number, and with the price-level mistake of the 2024
prototype (the wrong way), so an explanation that shows a made-up formula fails.
"""
import math
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from rulemark.explain import explain
from rulemark.market_state import MarketState
from rulemark.metrics_engine import MetricsEngine
from rulemark.providers.base import Tick
from rulemark.providers.replay import generate_daily_bars

NY = ZoneInfo("America/New_York")
DAY = date(2026, 1, 5)


def build(symbol="STK", beta=1.2, with_ticks=True):
    index_bars = generate_daily_bars("IDX", DAY, 300, 1, volatility=0.009)
    stock_bars = generate_daily_bars(
        symbol, DAY, 300, 1, volatility=0.01, market=index_bars, beta=beta, drop_prob=0.02
    )
    stock, index = MarketState(symbol, stock_bars), MarketState("IDX", index_bars)
    if with_ticks:
        for i, (state, prices) in enumerate(
            [(stock, [stock_bars[-1].close * f for f in (1.0, 1.01, 0.985, 0.99)]),
             (index, [index_bars[-1].close * f for f in (1.0, 1.002, 0.996, 0.998)])]
        ):
            for k, p in enumerate(prices):
                state.on_tick(Tick(state.symbol, datetime(2026, 1, 5, 9, 30 + k, tzinfo=NY),
                                   round(p, 2), 10.0, "test"))
    return stock, index


def test_every_explained_value_equals_the_engine_value():
    stock, index = build()
    engine = MetricsEngine()
    m = engine.compute(stock, index)
    e = explain(stock, index, engine)
    for w, v in m.volatility.items():
        assert e[f"vol_{w}"]["value"] == pytest.approx(v, rel=1e-12)
    assert e["max_drawdown"]["value"] == pytest.approx(m.max_drawdown, rel=1e-12)
    assert e["intraday_drawdown"]["value"] == pytest.approx(m.intraday_drawdown, rel=1e-12)
    assert e["intraday_max_drawdown"]["value"] == pytest.approx(m.intraday_max_drawdown, rel=1e-12)
    assert e["beta"]["value"] == pytest.approx(m.beta, rel=1e-12)
    assert e["atr_pct"]["value"] == pytest.approx(m.atr_pct, rel=1e-12)


def test_volatility_inputs_reproduce_the_value_and_it_is_not_price_std():
    stock, index = build()
    e = explain(stock, index, MetricsEngine())["vol_30"]
    i = e["inputs"]
    assert i["returns_used"] == 30
    # right way: stdev of daily log returns times sqrt(252), from the shown inputs
    assert i["stdev_daily"] * i["annualisation"] == pytest.approx(e["value"], rel=1e-12)
    assert i["annualisation"] == pytest.approx(math.sqrt(252))
    # wrong way (2024 prototype): std of the price LEVEL is a number of dollars, not a rate
    prices = np.append(stock.closes, stock.last_price)[-31:]
    assert prices.std() > 1.0 and e["value"] < 1.0


def test_drawdown_inputs_name_a_real_peak_and_trough():
    stock, index = build()
    e = explain(stock, index, MetricsEngine())["max_drawdown"]
    i = e["inputs"]
    assert i["trough_price"] / i["peak_price"] - 1 == pytest.approx(e["value"], rel=1e-12)
    assert i["peak_date"] <= i["trough_date"]
    assert i["window_days"] == 252


def test_intraday_inputs():
    stock, index = build()
    e = explain(stock, index, MetricsEngine())["intraday_drawdown"]
    assert e["inputs"]["price"] / e["inputs"]["high_today"] - 1 == pytest.approx(e["value"])


def test_beta_inputs_reproduce_the_value():
    stock, index = build()
    e = explain(stock, index, MetricsEngine())["beta"]
    i = e["inputs"]
    assert i["covariance"] / i["market_variance"] == pytest.approx(e["value"], rel=1e-9)
    assert i["returns_used"] == 252


def test_atr_inputs_reproduce_the_value():
    stock, index = build()
    e = explain(stock, index, MetricsEngine())["atr_pct"]
    assert e["inputs"]["atr"] / e["inputs"]["price"] == pytest.approx(e["value"], rel=1e-12)


def test_not_enough_history_gives_none_and_says_how_much_there_is():
    stock = MarketState("STK", generate_daily_bars("STK", DAY, 12, 1))
    e = explain(stock, None, MetricsEngine())
    assert e["vol_30"]["value"] is None and e["vol_30"]["inputs"]["available"] == 11
    assert e["beta"]["value"] is None
