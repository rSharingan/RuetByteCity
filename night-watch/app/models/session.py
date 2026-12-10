"""Define the starter state for an in-memory session."""

from pydantic import BaseModel


class SessionState(BaseModel):
    session_id: str
