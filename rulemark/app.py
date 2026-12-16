"""The web app: REST + websocket + the static front end (plan 8, step 8, minimal).

Run it with `python -m rulemark`. Storage, alerts, Telegram, insights and live
providers come in later steps; today the data source is the simulated demo market.
"""
import asyncio
import contextlib
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Protocol
from urllib.parse import urlparse

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.staticfiles import StaticFiles
from pydantic import Base64Bytes, BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import HTTPConnection

from rulemark.config import Settings, get_settings
from rulemark.demo import DEMO_INDEX, DEMO_NAMES, DemoProvider
from rulemark.hub import Hub
from rulemark.providers.base import MarketDataProvider
from rulemark.refcard import build_card
from rulemark.refdata import RefDataUnavailable, RefIndex
from rulemark.rules import MAX_NOTE, RuleBook, RuleError
from rulemark.speech import NothingToSay, Speaker

STATIC_DIR = Path(__file__).parent / "static"
log = logging.getLogger("rulemark.app")


@dataclass(frozen=True)
class User:
    id: str
    name: str


def get_current_user(conn: HTTPConnection) -> User:
    """The one place that decides who is calling (plan 3c).

    Today there is a single local user. Real sign-in for the SaaS version replaces
    only this function; every route already depends on it.
    """
    return User(id="local", name="Local user")


CurrentUser = Annotated[User, Depends(get_current_user)]


def _origin_allowed(ws: WebSocket) -> bool:
    """Block other websites from opening our websocket (cross-site hijacking).

    Browsers always send Origin on a websocket handshake. A page on another site
    would carry its own origin, so only an Origin equal to the Host we were reached
    on (or no Origin, i.e. a non-browser client such as a script) is accepted.
    """
    origin = ws.headers.get("origin")
    if origin is None:
        return True
    return urlparse(origin).netloc == ws.headers.get("host")


def this_pc_only(app: FastAPI) -> None:
    """Answer only requests addressed to this PC.

    Without it, a website could point its own address at 127.0.0.1 (DNS rebinding) and read
    the user's private messages. Used whenever the server listens on this PC only.
    """
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


class NewRule(BaseModel):
    symbol: str
    level: float
    note: str = ""
    audio: Base64Bytes | None = None  # webm; inside the JSON so a rule is saved whole or not at all


class Speech(BaseModel):
    text: str = Field(max_length=MAX_NOTE)
    voice: Literal["man", "woman"] = "man"


class RefDataSource(Protocol):
    """Where the ticker card gets its reference lists (a RefDataLoader, or a fixed index)."""

    def get(self) -> tuple[RefIndex, list[str]]: ...


class _FixedSource:
    def __init__(self, index: RefIndex) -> None:
        self._index = index

    def get(self) -> tuple[RefIndex, list[str]]:
        return self._index, []


def create_app(
    settings: Settings | None = None,
    provider: MarketDataProvider | None = None,
    *,
    names: dict[str, str] | None = None,
    index: str = DEMO_INDEX,
    demo: bool | None = None,
    refdata: RefDataSource | None = None,
    flush_interval: float = 0.05,
    rules: RuleBook | None = None,
    speaker: Speaker | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    is_demo = provider is None if demo is None else demo
    if provider is None:
        provider = DemoProvider(
            seed=settings.demo_seed, speed=settings.demo_speed, warmup_minutes=45
        )
    rules = rules or RuleBook()  # no file given: kept in memory only
    hub = Hub(
        provider, names or DEMO_NAMES, index, demo=is_demo,
        flush_interval=flush_interval,
        speed=getattr(provider, "speed", None),
        rules=rules,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await hub.load(getattr(provider, "start_day", date.today()))
        hub.start()
        try:
            yield
        finally:
            await hub.stop()
            rules.close()
            if speaker:
                speaker.release()

    app = FastAPI(title=settings.app_display_name, lifespan=lifespan)
    if refdata is None:
        if is_demo:
            # Demo and public build: the FICTIONAL file only. The real downloader is not
            # even constructed (decisions.md #17).
            from rulemark.demo_refdata import demo_index
            refdata = _FixedSource(demo_index())
        else:
            # Imported only here: the public build leaves the downloader out (rulemark.spec).
            from rulemark.refdata_fetch import RefDataLoader
            ua = settings.sec_user_agent.get_secret_value() if settings.sec_user_agent else None
            refdata = RefDataLoader(sec_user_agent=ua)  # downloads on the first card request
    ref_source = refdata
    app.state.hub = hub

    def feed_or_404(symbol: str):
        feed = hub.feeds.get(symbol.upper())
        if feed is None:
            raise HTTPException(status_code=404, detail="unknown symbol")
        return feed

    @app.get("/api/symbols")
    async def list_symbols(user: CurrentUser):
        return {**hub.status(), "name": settings.app_display_name, "symbols": hub.rows()}

    @app.get("/api/symbols/{symbol}/history")
    async def history(symbol: str, user: CurrentUser):
        return hub.history(feed_or_404(symbol))

    @app.get("/api/symbols/{symbol}/explain")
    async def explain_metrics(symbol: str, user: CurrentUser):
        return hub.explain(feed_or_404(symbol))

    @app.get("/api/ticker/{symbol}/card")
    async def ticker_card(symbol: str, user: CurrentUser):
        # The first call of the day may download the lists: keep that off the event loop.
        try:
            index, notes = await asyncio.to_thread(ref_source.get)
        except RefDataUnavailable:
            raise HTTPException(status_code=503, detail="reference lists not available yet") from None
        try:
            return await asyncio.to_thread(build_card, index, symbol, notes)  # scans ~16,000 names
        except ValueError:
            raise HTTPException(status_code=422, detail="not a ticker symbol") from None

    # ---------- the user's own levels and messages (I1) ----------

    @app.get("/api/rules")
    async def list_rules(user: CurrentUser):
        return {"rules": rules.rules_of(user.id)}

    @app.post("/api/rules", status_code=201)
    async def add_rule(new: NewRule, user: CurrentUser):
        feed = feed_or_404(new.symbol)
        price = feed.state.last_price or (feed.daily[-1].close if feed.daily else 0.0)
        try:
            return rules.add(user.id, feed.symbol, new.level, price, note=new.note, audio=new.audio)
        except RuleError as exc:
            raise HTTPException(status_code=422, detail=exc.code) from None

    @app.get("/api/rules/{rule_id}/audio")
    async def rule_audio(rule_id: int, user: CurrentUser):
        audio = rules.audio(user.id, rule_id)
        if audio is None:
            raise HTTPException(status_code=404, detail="no recording")
        return Response(audio, media_type="audio/webm", headers={"cache-control": "no-store"})

    @app.put("/api/rules/{rule_id}/seen", status_code=204)
    async def rule_seen(rule_id: int, user: CurrentUser):
        if not rules.mark_seen(user.id, rule_id):
            raise HTTPException(status_code=404, detail="unknown rule")

    @app.delete("/api/rules/{rule_id}", status_code=204)
    async def delete_rule(rule_id: int, user: CurrentUser):
        if not rules.delete(user.id, rule_id):
            raise HTTPException(status_code=404, detail="unknown rule")

    @app.delete("/api/rules", status_code=204)
    async def delete_all_rules(user: CurrentUser):
        rules.delete_all(user.id)

    # ---------- AI voice, made on this PC (optional) ----------

    @app.get("/api/speech")
    async def speech_available(user: CurrentUser):
        return {"available": speaker is not None and speaker.available}

    @app.post("/api/speech")
    async def speech(new: Speech, user: CurrentUser):
        if speaker is None or not speaker.available:
            raise HTTPException(status_code=404, detail="no AI voice on this PC")
        try:
            sound = await asyncio.to_thread(speaker.wav, new.text, new.voice)  # takes seconds
        except NothingToSay:
            raise HTTPException(status_code=422, detail="nothing to say") from None
        return Response(sound, media_type="audio/wav", headers={"cache-control": "no-store"})

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket, user: CurrentUser):
        if not _origin_allowed(ws):
            await ws.close(code=1008)  # policy violation
            return
        await ws.accept()
        queue = hub.subscribe()
        await ws.send_text(json.dumps(
            {"type": "snapshot", **hub.status(), "symbols": hub.rows()}
        ))

        async def sender() -> None:
            try:
                while (text := await queue.get()) is not None:
                    await ws.send_text(text)
                await ws.close(code=1001)  # server is shutting down
            except (RuntimeError, WebSocketDisconnect):
                pass  # the browser went away mid-send; the receive loop below cleans up

        send_task = asyncio.create_task(sender())
        try:
            while True:  # we expect no messages; reading is how a closed socket is noticed
                await ws.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            send_task.cancel()
            hub.unsubscribe(queue)
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await ws.close()

    # Mounted last so it never shadows the API routes above.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
