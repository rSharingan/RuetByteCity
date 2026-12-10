"""Define the starter decision response."""

from pydantic import BaseModel


class DecisionResponse(BaseModel):
    decision: str
