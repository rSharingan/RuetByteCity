"""Test derivation of the transaction amount signal."""

from app.models.event import Event
from app.services.feature_engine import transaction_amount
from tests import transaction


def test_amount_feature_preserves_minor_units() -> None:
    event = Event.model_validate(transaction())
    amount = transaction_amount(event)
    assert type(amount) is int
    assert amount == 250_000
