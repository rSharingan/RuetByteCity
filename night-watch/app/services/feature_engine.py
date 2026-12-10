"""Derive fraud signals from a transaction and its prior session history."""

from dataclasses import dataclass

from app.models.event import Event
from app.services.history_manager import ProcessedEvent


@dataclass(frozen=True)
class TransactionFeatures:
    amount_minor: int
    prior_event_count: int


def extract_features(
    event: Event, prior_events: tuple[ProcessedEvent, ...]
) -> TransactionFeatures:
    return TransactionFeatures(
        amount_minor=event.amount_minor,
        prior_event_count=len(prior_events),
    )
