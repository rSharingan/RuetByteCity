"""Test derivation of transaction and session history signals."""

from app.models.event import Event
from app.models.response import DecisionResponse
from app.services.feature_engine import extract_features
from app.services.history_manager import ProcessedEvent
from tests import transaction


def test_amount_feature_preserves_minor_units() -> None:
    event = Event.model_validate(transaction())
    features = extract_features(event, ())
    assert type(features.amount_minor) is int
    assert features.amount_minor == 250_000
    assert features.prior_event_count == 0


def test_features_count_prior_accepted_events() -> None:
    first = Event.model_validate(transaction(event_id="evt-001"))
    second = Event.model_validate(transaction(event_id="evt-002"))
    current = Event.model_validate(transaction(event_id="evt-003"))
    history = (
        ProcessedEvent(first, DecisionResponse(decision="allow")),
        ProcessedEvent(second, DecisionResponse(decision="block")),
    )

    assert extract_features(current, history).prior_event_count == 2
