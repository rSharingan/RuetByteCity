"""Derive fraud signals from a transaction and its prior session history."""

from dataclasses import dataclass

from app.models.event import Event
from app.services.history_manager import ProcessedEvent

RECENT_WINDOW_SECONDS = 60


@dataclass(frozen=True)
class TransactionFeatures:
    amount_minor: int
    prior_event_count: int
    prior_avg_amount_minor: int | None
    prior_max_amount_minor: int | None
    prior_event_count_last_60s: int


def extract_features(
    event: Event, prior_events: tuple[ProcessedEvent, ...], *, now: float
) -> TransactionFeatures:
    """Summarize prior amounts, rounding the average down to whole minor units."""
    prior_amounts = tuple(record.event.amount_minor for record in prior_events)
    count = len(prior_amounts)
    window_start = now - RECENT_WINDOW_SECONDS
    return TransactionFeatures(
        amount_minor=event.amount_minor,
        prior_event_count=count,
        prior_avg_amount_minor=sum(prior_amounts) // count if count else None,
        prior_max_amount_minor=max(prior_amounts, default=None),
        prior_event_count_last_60s=sum(
            window_start <= record.accepted_at <= now for record in prior_events
        ),
    )
