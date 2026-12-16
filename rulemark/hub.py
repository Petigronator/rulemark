"""The live core of the server: feed -> state -> metrics -> coalesced broadcast.

Flow (plan 3a): the provider's ticks update one MarketState per symbol (cheap, O(1)).
Instead of recomputing and sending on every tick, a flusher runs every
`flush_interval` seconds (50 ms = at most 20 updates per symbol per second, plan 3b)
and sends one update per symbol that changed: the latest tick, the current minute
candle, today's day bar and freshly computed metrics. Everything runs on one asyncio
loop, so the REST handlers read the same state without locks.
"""
import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from rulemark.explain import explain
from rulemark.market_state import MarketState
from rulemark.metrics_engine import Metrics, MetricsEngine
from rulemark.providers.base import Bar, MarketDataProvider, Tick
from rulemark.rules import RuleBook

log = logging.getLogger("rulemark.hub")
NY = ZoneInfo("America/New_York")
MAX_DAILY_BARS = 400
HISTORY_DAYS = 600  # calendar days requested from the provider at start-up


def chart_time(ts: datetime) -> int:
    """Seconds for lightweight-charts, shifted so the axis shows New York clock time.

    The chart library draws timestamps as UTC. Adding the New York offset makes
    09:30 on the axis mean 09:30 at the exchange, whatever this PC's time zone is.
    """
    return int(ts.timestamp() + ts.astimezone(NY).utcoffset().total_seconds())


def bar_json(bar: Bar) -> dict:
    return {"time": chart_time(bar.ts), "open": bar.open, "high": bar.high,
            "low": bar.low, "close": bar.close}


def metrics_json(m: Metrics) -> dict:
    return {
        "vol": {str(w): v for w, v in m.volatility.items()},
        "max_drawdown": m.max_drawdown,
        "intraday_drawdown": m.intraday_drawdown,
        "intraday_max_drawdown": m.intraday_max_drawdown,
        "beta": m.beta,
        "atr": m.atr,
        "atr_pct": m.atr_pct,
    }


@dataclass
class Feed:
    symbol: str
    name: str
    is_index: bool
    state: MarketState
    daily: list[Bar]  # completed days WITH opens (MarketState keeps only H/L/C)
    minutes: list[Bar] = field(default_factory=list)  # today's finished 1-minute bars
    dirty: bool = False
    last_tick: Tick | None = None
    finished: list[Bar] = field(default_factory=list)  # minute bars closed since last flush


class Hub:
    def __init__(
        self,
        provider: MarketDataProvider,
        names: dict[str, str],
        index: str,
        *,
        demo: bool,
        engine: MetricsEngine | None = None,
        flush_interval: float = 0.05,
        speed: float | None = None,
        rules: RuleBook | None = None,
    ) -> None:
        self.provider = provider
        self.index = index
        self.demo = demo
        self.speed = speed
        self.rules = rules
        self.engine = engine or MetricsEngine()
        self.flush_interval = flush_interval
        self.names = names
        self.feeds: dict[str, Feed] = {}
        self.ticks_processed = 0
        self.updates_sent = 0
        self._subscribers: set[asyncio.Queue] = set()
        self._tasks: list[asyncio.Task] = []

    # ---------- lifecycle ----------

    async def load(self, today: date) -> None:
        """Fetch daily history for every symbol and build the states."""
        start = today - timedelta(days=HISTORY_DAYS)
        for symbol, name in self.names.items():
            bars = await self.provider.get_daily_bars(symbol, start, today)
            self.feeds[symbol] = Feed(
                symbol, name, symbol == self.index, MarketState(symbol, bars),
                bars[-MAX_DAILY_BARS:],
            )

    def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._pump(), name="hub-pump"),
            asyncio.create_task(self._flusher(), name="hub-flusher"),
        ]
        for task in self._tasks:
            task.add_done_callback(self._report_crash)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        for queue in list(self._subscribers):
            queue.put_nowait(None)  # tells each websocket handler to finish

    @staticmethod
    def _report_crash(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            log.error("%s stopped with an error", task.get_name(), exc_info=task.exception())

    # ---------- feed side ----------

    async def _pump(self) -> None:
        stream = self.provider.stream(set(self.feeds))
        try:
            async for item in stream:
                if isinstance(item, Tick):
                    self.on_tick(item)
        finally:
            await stream.aclose()

    def on_tick(self, tick: Tick) -> None:
        feed = self.feeds.get(tick.symbol)
        if feed is None:
            return
        state = feed.state
        before = (state.session_date, state.candle.current, state.tick_count)
        finished = state.on_tick(tick)
        if state.tick_count == before[2]:
            return  # a late tick was refused by the state; nothing changed
        self.ticks_processed += 1
        if before[0] is not None and state.session_date != before[0]:
            self._fold_day(feed, before[1])
        elif finished is not None:
            feed.minutes.append(finished)
            feed.finished.append(finished)
        feed.dirty = True
        feed.last_tick = tick
        if self.rules is not None:
            # Every trade is checked, not only the coalesced updates, so no touch is missed.
            # One local user today: with more users this must go to the rule's owner only.
            for rule in self.rules.on_price(tick.symbol, tick.price, chart_time(tick.ts)):
                self._broadcast(json.dumps({"type": "rule_reached", "rule": rule}))

    @staticmethod
    def _fold_day(feed: Feed, last_candle: Bar | None) -> None:
        """A new session started: the previous day becomes one daily bar."""
        minutes = feed.minutes + ([last_candle] if last_candle is not None else [])
        feed.minutes, feed.finished = [], []
        if not minutes:
            return
        day = minutes[0].ts.astimezone(NY).date()
        feed.daily.append(Bar(
            feed.symbol, datetime.combine(day, datetime.min.time(), tzinfo=NY),
            minutes[0].open, max(b.high for b in minutes), min(b.low for b in minutes),
            minutes[-1].close, sum(b.volume for b in minutes),
        ))
        del feed.daily[:-MAX_DAILY_BARS]

    # ---------- reading state (REST and websocket share these) ----------

    def _market(self, feed: Feed) -> MarketState | None:
        return None if feed.is_index else self.feeds[self.index].state

    def session(self) -> str | None:
        day = self.feeds[self.index].state.session_date
        return day.isoformat() if day else None

    def row(self, feed: Feed) -> dict:
        """The latest snapshot of one symbol (what the watchlist shows)."""
        m = self.engine.compute(feed.state, self._market(feed))
        closes = feed.state.closes
        prev_close = float(closes[-1]) if closes.size else None
        change = None if prev_close is None or m.price is None else m.price - prev_close
        return {
            "symbol": feed.symbol,
            "name": feed.name,
            "is_index": feed.is_index,
            "price": m.price,
            "prev_close": prev_close,
            "change": change,
            "change_pct": None if change is None else change / prev_close,
            "session": feed.state.session_date.isoformat() if feed.state.session_date else None,
            "metrics": metrics_json(m),
        }

    def day_bar(self, feed: Feed) -> dict | None:
        s = feed.state
        if s.today_open is None:
            return None
        midnight = datetime.combine(s.session_date, datetime.min.time(), tzinfo=NY)
        return {"time": chart_time(midnight), "open": s.today_open, "high": s.today_high,
                "low": s.today_low, "close": s.last_price}

    def history(self, feed: Feed) -> dict:
        today = self.day_bar(feed)
        current = feed.state.candle.current
        return {
            "symbol": feed.symbol,
            "session": feed.state.session_date.isoformat() if feed.state.session_date else None,
            "daily": [bar_json(b) for b in feed.daily] + ([today] if today else []),
            "minute": [bar_json(b) for b in feed.minutes]
            + ([bar_json(current)] if current else []),
        }

    def explain(self, feed: Feed) -> dict:
        return {
            "symbol": feed.symbol,
            "session": feed.state.session_date.isoformat() if feed.state.session_date else None,
            "metrics": explain(feed.state, self._market(feed), self.engine),
        }

    def rows(self) -> list[dict]:
        return [self.row(feed) for feed in self.feeds.values()]

    def status(self) -> dict:
        return {
            "demo": self.demo,
            "source": self.provider.name,
            "speed": self.speed,
            "index": self.index,
            "session": self.session(),
            "ticks_processed": self.ticks_processed,
        }

    # ---------- broadcast side ----------

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def _broadcast(self, text: str) -> None:
        for queue in self._subscribers:
            if queue.full():  # a stuck browser must not stall the others: drop its oldest
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(text)

    def build_updates(self) -> list[dict]:
        """One update per symbol that changed since the last call (and clears the flags)."""
        updates = []
        for feed in self.feeds.values():
            if not feed.dirty:
                continue
            feed.dirty = False
            tick, current = feed.last_tick, feed.state.candle.current
            updates.append({
                **self.row(feed),
                "tick": {"time": chart_time(tick.ts), "price": tick.price, "size": tick.size},
                "candle": bar_json(current) if current else None,
                "finished": [bar_json(b) for b in feed.finished],
                "day": self.day_bar(feed),
            })
            feed.finished = []
        return updates

    async def _flusher(self) -> None:
        while True:
            await asyncio.sleep(self.flush_interval)
            if not self._subscribers:  # nobody listening: do not pile up work or memory
                for feed in self.feeds.values():
                    feed.dirty = False
                    feed.finished = []
                continue
            updates = self.build_updates()
            if updates:
                self.updates_sent += len(updates)
                self._broadcast(json.dumps({"type": "update", "updates": updates}))
