"""Amounts remain integer whole Taka throughout the foundation."""

from app.models.event import parse_event
from app.services.feature_engine import transaction_amount
from tests import event


def test_amount_preserves_whole_taka():
    amount = 2**40 + 3
    transfer = parse_event(event("TRANSFER", amount=amount))
    assert type(transaction_amount(transfer)) is int
    assert transaction_amount(transfer) == amount
