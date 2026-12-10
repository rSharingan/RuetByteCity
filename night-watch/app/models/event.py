"""Define the starter event payload."""

from pydantic import BaseModel


class Event(BaseModel):
    event_id: str
    session_id: str
    event_type: str
