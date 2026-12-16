"""Who is calling. The one place that changes when the SaaS version gets real sign-in (plan 3c)."""
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from starlette.requests import HTTPConnection


@dataclass(frozen=True)
class User:
    id: str
    name: str


def get_current_user(conn: HTTPConnection) -> User:
    """Today there is a single local user. Every route already depends on this function."""
    return User(id="local", name="Local user")


CurrentUser = Annotated[User, Depends(get_current_user)]
