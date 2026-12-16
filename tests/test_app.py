"""The web app: REST shapes, websocket updates, coalescing, clean start/stop."""
import math
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from rulemark.app import create_app
from rulemark.config import Settings
from rulemark.demo import DEMO_INDEX, DEMO_NAMES, DEMO_SYMBOLS, DemoProvider
from rulemark.hub import Hub
from rulemark.users import get_current_user

METRIC_KEYS = {"vol", "max_drawdown", "intraday_drawdown", "intraday_max_drawdown",
               "beta", "atr", "atr_pct"}


def make_app(speed=3000.0, **kwargs):
    # Fast replay so a test sees updates within a fraction of a second.
    provider = DemoProvider(seed=7, speed=speed, warmup_minutes=20)
    return create_app(Settings(_env_file=None), provider, demo=True, **kwargs)


@pytest.fixture
def client():
    with TestClient(make_app()) as c:
        yield c


# ---------- REST ----------

def test_symbols_lists_everything_with_a_snapshot(client):
    body = client.get("/api/symbols").json()
    assert body["demo"] is True and body["source"] == "demo-simulated"
    assert body["index"] == DEMO_INDEX
    rows = {r["symbol"]: r for r in body["symbols"]}
    assert set(rows) == set(DEMO_SYMBOLS)
    for row in rows.values():
        assert {"symbol", "name", "is_index", "price", "prev_close", "change",
                "change_pct", "session", "metrics"} <= row.keys()
        assert set(row["metrics"]) == METRIC_KEYS
        assert set(row["metrics"]["vol"]) == {"10", "20", "30", "60"}
        assert row["price"] > 0 and row["name"] == DEMO_NAMES[row["symbol"]]
    assert rows[DEMO_INDEX]["is_index"] and rows[DEMO_INDEX]["metrics"]["beta"] is None
    stock = next(r for r in rows.values() if not r["is_index"])
    assert stock["metrics"]["beta"] is not None  # beta against the fictional index


def test_history_has_daily_and_minute_bars_in_time_order(client):
    h = client.get("/api/symbols/ARVO/history").json()
    assert h["symbol"] == "ARVO"
    assert len(h["daily"]) >= 252
    for series in (h["daily"], h["minute"]):
        times = [b["time"] for b in series]
        assert times == sorted(times) and len(set(times)) == len(times)
        assert all(b["low"] <= min(b["open"], b["close"]) <= max(b["open"], b["close"]) <= b["high"]
                   for b in series)
    assert len(h["minute"]) >= 1  # warm-up already delivered some of today


def test_explain_returns_inputs_for_every_metric(client):
    e = client.get("/api/symbols/ARVO/explain").json()["metrics"]
    assert {"vol_10", "vol_30", "max_drawdown", "intraday_drawdown", "beta", "atr_pct"} <= set(e)
    assert all({"value", "inputs"} <= v.keys() for v in e.values())


@pytest.mark.parametrize("path", ["history", "explain"])
def test_unknown_symbol_is_404(client, path):
    assert client.get(f"/api/symbols/NOPE/{path}").status_code == 404


def test_symbol_lookup_ignores_case(client):
    assert client.get("/api/symbols/arvo/history").status_code == 200


def test_front_end_is_served_at_the_root(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]


def test_every_api_route_goes_through_get_current_user():
    # The SaaS swap point: replacing this one dependency must guard all routes.
    app = make_app()

    def nobody():
        raise HTTPException(status_code=401)

    app.dependency_overrides[get_current_user] = nobody
    with TestClient(app) as c:
        for path in ("/api/symbols", "/api/symbols/ARVO/history", "/api/symbols/ARVO/explain",
                     "/api/ticker/ARVO/card", "/api/rules", "/api/speech"):
            assert c.get(path).status_code == 401, path
        with pytest.raises(WebSocketDisconnect), c.websocket_connect("/ws"):
            pass


# ---------- websocket ----------

def test_websocket_sends_a_snapshot_then_live_updates(client):
    with client.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot" and len(first["symbols"]) == len(DEMO_SYMBOLS)
        update = ws.receive_json()
        assert update["type"] == "update" and update["updates"]
        u = update["updates"][0]
        assert {"symbol", "price", "change_pct", "tick", "candle", "day", "metrics",
                "session", "finished"} <= u.keys()
        assert u["tick"]["price"] > 0 and u["candle"]["high"] >= u["candle"]["low"]
        assert set(u["metrics"]) == METRIC_KEYS


def test_websocket_coalesces_to_about_20_updates_per_second_per_symbol():
    # Ticks arrive far faster than 20/s per symbol (speed 20000), yet the browser
    # must receive at most one update per symbol per 50 ms.
    with TestClient(make_app(speed=20000.0)) as c, c.websocket_connect("/ws") as ws:
        ws.receive_json()  # snapshot
        counts: dict[str, int] = {}
        start = time.monotonic()
        while time.monotonic() - start < 1.5:
            for u in ws.receive_json()["updates"]:
                counts[u["symbol"]] = counts.get(u["symbol"], 0) + 1
        elapsed = time.monotonic() - start
        ticks = c.app.state.hub.ticks_processed
        assert counts, "no updates received"
        assert max(counts.values()) / elapsed <= 22  # 20/s plus timer jitter
        # and coalescing really dropped intermediate ticks:
        assert ticks > 3 * sum(counts.values())


def test_websocket_rejects_a_page_from_another_site(client):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(
        "/ws", headers={"origin": "http://evil.example"}
    ):
        pass
    with client.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
        assert ws.receive_json()["type"] == "snapshot"


# ---------- lifecycle ----------

def test_app_starts_and_stops_cleanly():
    app = make_app()
    with TestClient(app) as c:
        hub = app.state.hub
        assert len(hub._tasks) == 2 and not any(t.done() for t in hub._tasks)
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
        tasks = list(hub._tasks)
    assert hub._tasks == [] and all(t.done() for t in tasks)  # nothing left running


def test_a_client_that_disconnects_is_forgotten():
    app = make_app()
    with TestClient(app) as c:
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
        time.sleep(0.3)
        assert app.state.hub._subscribers == set()
        assert c.get("/api/symbols").status_code == 200  # server still fine


# ---------- hub logic without a network ----------

async def _loaded_hub():
    provider = DemoProvider(seed=7, speed=math.inf)
    hub = Hub(provider, DEMO_NAMES, DEMO_INDEX, demo=True)
    await hub.load(provider.start_day)
    return provider, hub


@pytest.mark.asyncio
async def test_many_ticks_become_one_update_with_the_latest_values():
    provider, hub = await _loaded_hub()
    n = 0
    async for tick in provider.stream({"ARVO", DEMO_INDEX}):
        hub.on_tick(tick)
        n += 1
        if n == 2000:
            break
    updates = hub.build_updates()
    assert sorted(u["symbol"] for u in updates) == ["ARVO", DEMO_INDEX]
    arvo = next(u for u in updates if u["symbol"] == "ARVO")
    assert arvo["price"] == hub.feeds["ARVO"].state.last_price  # the latest, not an old tick
    assert hub.build_updates() == []  # flags cleared: nothing new, nothing sent


@pytest.mark.asyncio
async def test_a_new_session_folds_the_old_day_into_one_daily_bar():
    provider, hub = await _loaded_hub()
    daily_before = len(hub.feeds["ARVO"].daily)
    first_day = provider.start_day
    async for tick in provider.stream({"ARVO", DEMO_INDEX}):
        if tick.symbol == "ARVO" and tick.ts.date() > first_day:
            break
        hub.on_tick(tick)
    feed = hub.feeds["ARVO"]
    # We stopped just before ARVO's first tick of day 2; apply it now.
    assert len(feed.daily) == daily_before and len(feed.minutes) > 300
    hub.on_tick(tick)
    assert len(feed.daily) == daily_before + 1
    day1 = feed.daily[-1]
    assert day1.low <= min(day1.open, day1.close) and day1.high >= max(day1.open, day1.close)
    assert day1.close == pytest.approx(feed.state.closes[-1])  # same close the metrics use
    assert len(feed.minutes) <= 1  # the minute list restarted for the new day
