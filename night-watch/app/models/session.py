"""Represent an account's session and its committed event order."""

from pydantic import BaseModel, ConfigDict


class SessionState(BaseModel):
    model_config = ConfigDict(frozen=True)

    session_id: str
    account_id: str
    event_ids: tuple[str, ...] = ()
