"""Represent processed events, resolve retries, and look up session history."""

from collections.abc import Mapping
from dataclasses import dataclass

from legacy_demo.app.models.event import Event
from legacy_demo.app.models.response import DecisionResponse
from legacy_demo.app.models.session import SessionState
from legacy_demo.app.services.rule_engine import EvaluationResult


class EventConflict(ValueError):
    """An event ID was used for a different payload."""


@dataclass(frozen=True)
class ProcessedEvent:
    event: Event
    response: DecisionResponse
    accepted_at: float
    evaluation: EvaluationResult | None = None

    def retry(self, event: Event) -> DecisionResponse:
        if event != self.event:
            raise EventConflict("Event ID already exists with a different payload")
        return self.response


def session_history(
    session: SessionState, events: Mapping[str, ProcessedEvent]
) -> tuple[ProcessedEvent, ...]:
    """Return a session's accepted events in commit order."""
    return tuple(events[event_id] for event_id in session.event_ids)
