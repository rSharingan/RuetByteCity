"""Represent processed events and resolve retries."""

from dataclasses import dataclass

from app.models.event import Event
from app.models.response import DecisionResponse


class EventConflict(ValueError):
    """An event ID was used for a different payload."""


@dataclass(frozen=True)
class ProcessedEvent:
    event: Event
    response: DecisionResponse

    def retry(self, event: Event) -> DecisionResponse:
        if event != self.event:
            raise EventConflict("Event ID already exists with a different payload")
        return self.response
