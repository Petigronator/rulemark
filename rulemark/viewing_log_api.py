"""Routes of concept I2: the viewing log, the answer about recording, and "My rule"."""
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from rulemark.hub import Feed
from rulemark.kept_notes import OwnRuleError
from rulemark.users import CurrentUser
from rulemark.viewing_log import ViewingLog


class Recording(BaseModel):
    on: bool


class Check(BaseModel):
    symbol: str
    kind: Literal["select", "return"]


class OwnRule(BaseModel):
    text: str


def viewing_log_router(viewing_log: ViewingLog, feed_or_404: Callable[[str], Feed]) -> APIRouter:
    router = APIRouter(prefix="/api/log")

    @router.get("")
    async def read_log(user: CurrentUser, response: Response):
        response.headers["cache-control"] = "no-store"  # no copy in the browser's files
        return viewing_log.summary(user.id)

    @router.delete("", status_code=204)
    async def delete_log(user: CurrentUser):
        viewing_log.delete(user.id)

    @router.put("/recording", status_code=204)
    async def set_recording(recording: Recording, user: CurrentUser):
        viewing_log.set_recording(user.id, recording.on)

    @router.post("/check", status_code=204)
    async def add_check(check: Check, user: CurrentUser):
        viewing_log.check(user.id, feed_or_404(check.symbol).symbol, check.kind)

    @router.put("/rules/{symbol}", status_code=204)
    async def save_own_rule(symbol: str, rule: OwnRule, user: CurrentUser):
        try:
            viewing_log.notes.save_own_rule(user.id, feed_or_404(symbol).symbol, rule.text)
        except OwnRuleError as exc:
            raise HTTPException(status_code=422, detail=exc.code) from None

    @router.delete("/rules/{symbol}", status_code=204)
    async def delete_own_rule(symbol: str, user: CurrentUser):
        viewing_log.notes.delete_own_rule(user.id, symbol.upper())

    return router
