"""Routes of concept I1: the user's own levels and messages, and the AI voice that reads them."""
import asyncio
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from rulemark.hub import Feed
from rulemark.rules import MAX_NOTE, RuleBook, RuleError
from rulemark.speech import NothingToSay, Speaker
from rulemark.users import CurrentUser


class NewRule(BaseModel):
    symbol: str
    level: float
    note: str = ""


class SpeechRequest(BaseModel):
    text: str = Field(max_length=MAX_NOTE)
    voice: Literal["man", "woman"] = "man"


def rules_router(rules: RuleBook, feed_or_404: Callable[[str], Feed]) -> APIRouter:
    router = APIRouter(prefix="/api/rules")

    @router.get("")
    async def list_rules(user: CurrentUser):
        return {"rules": rules.rules_of(user.id)}

    @router.post("", status_code=201)
    async def add_rule(new: NewRule, user: CurrentUser):
        feed = feed_or_404(new.symbol)
        try:
            return rules.add(user.id, feed.symbol, new.level, latest_price(feed), new.note)
        except RuleError as exc:
            raise HTTPException(status_code=422, detail=exc.code) from None

    @router.put("/{rule_id}/seen", status_code=204)
    async def mark_rule_seen(rule_id: int, user: CurrentUser):
        if not rules.mark_seen(user.id, rule_id):
            raise HTTPException(status_code=404, detail="unknown rule")

    @router.delete("/{rule_id}", status_code=204)
    async def delete_rule(rule_id: int, user: CurrentUser):
        if not rules.delete(user.id, rule_id):
            raise HTTPException(status_code=404, detail="unknown rule")

    @router.delete("", status_code=204)
    async def delete_all_rules(user: CurrentUser):
        rules.delete_all(user.id)

    return router


def latest_price(feed: Feed) -> float:
    if feed.state.last_price:
        return feed.state.last_price
    return feed.daily[-1].close if feed.daily else 0.0


def speech_router(speaker: Speaker | None) -> APIRouter:
    router = APIRouter(prefix="/api/speech")

    def is_available() -> bool:
        return speaker is not None and speaker.available

    @router.get("")
    async def speech_available(user: CurrentUser):
        return {"available": is_available()}

    @router.post("")
    async def read_aloud(request: SpeechRequest, user: CurrentUser):
        if not is_available():
            raise HTTPException(status_code=404, detail="no AI voice on this PC")
        try:
            # Takes seconds, so it runs in a thread and the prices keep moving.
            sound = await asyncio.to_thread(speaker.wav, request.text, request.voice)
        except NothingToSay:
            raise HTTPException(status_code=422, detail="nothing to say") from None
        return Response(sound, media_type="audio/wav", headers={"cache-control": "no-store"})

    return router
