"""Derive the transaction amount signal used by the demo rules."""

from app.models.event import Event


def transaction_amount(event: Event) -> int:
    return event.amount_minor
