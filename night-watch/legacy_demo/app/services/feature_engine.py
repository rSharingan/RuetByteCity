"""Derive fraud signals from a transaction and its prior session history."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Final, Iterable

from legacy_demo.app.models.event import Event
from legacy_demo.app.services.history_manager import ProcessedEvent

RECENT_WINDOW_SECONDS = 60

OUTGOING_EVENT_TYPES: Final = frozenset(
    {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
)
OUT_COUNT_WINDOWS: Final = (10, 15, 20, 25, 30)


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
    prior_amounts = tuple(transaction_amount(record.event) for record in prior_events)
    count = len(prior_amounts)
    window_start = now - RECENT_WINDOW_SECONDS
    return TransactionFeatures(
        amount_minor=transaction_amount(event),
        prior_event_count=count,
        prior_avg_amount_minor=sum(prior_amounts) // count if count else None,
        prior_max_amount_minor=max(prior_amounts, default=None),
        prior_event_count_last_60s=sum(
            window_start <= record.accepted_at <= now for record in prior_events
        ),
    )


def transaction_amount(event: Event) -> int:
    return event.amount_minor or event.amount or 0


def outgoing_count(event: Event, history: Iterable[Event], minutes: int) -> int:
    """Count prior same-account outgoing events in an inclusive time window."""
    if minutes not in OUT_COUNT_WINDOWS:
        raise ValueError(f"Unsupported outgoing-count window: {minutes} minutes")

    window_start = event.occurred_at - timedelta(minutes=minutes)
    count = 0
    seen_event_ids: set[str] = set()
    for previous in history:
        previous_key = previous.history_key
        if previous_key in seen_event_ids or previous_key == event.history_key:
            continue
        seen_event_ids.add(previous_key)
        if (
            previous.account_id == event.account_id
            and previous.event_type in OUTGOING_EVENT_TYPES
            and window_start <= previous.occurred_at <= event.occurred_at
        ):
            count += 1
    return count


def resolve_facts(event: Event, history: Iterable[Event]) -> dict[str, object]:
    """Calculate all supported facts before the current event is committed."""
    prior_events = tuple(history)
    facts: dict[str, object] = {"f.amount_minor": transaction_amount(event)}
    if event.amount is not None:
        facts["event.amount"] = event.amount
    facts.update(
        {
            f"f.out_count_{minutes}m": outgoing_count(
                event, prior_events, minutes
            )
            for minutes in OUT_COUNT_WINDOWS
        }
    )
    return facts
