"""Test derivation of transaction and session history signals."""

import pytest
from fastapi.testclient import TestClient

from legacy_demo.app.main import app
from legacy_demo.app.models.event import Event
from legacy_demo.app.models.response import DecisionResponse
from legacy_demo.app.services import event_processor
from legacy_demo.app.services.feature_engine import TransactionFeatures, extract_features
from legacy_demo.app.services.history_manager import ProcessedEvent
from legacy_demo.tests import transaction


def test_amount_feature_preserves_minor_units() -> None:
    event = Event.model_validate(transaction())
    features = extract_features(event, (), now=0)
    assert type(features.amount_minor) is int
    assert features.amount_minor == 250_000
    assert features.prior_event_count == 0
    assert features.prior_avg_amount_minor is None
    assert features.prior_max_amount_minor is None
    assert features.prior_event_count_last_60s == 0


def test_features_summarize_prior_accepted_events_in_minor_units() -> None:
    first = Event.model_validate(transaction(event_id="evt-001", amount_minor=50_001))
    second = Event.model_validate(transaction(event_id="evt-002", amount_minor=70_000))
    current = Event.model_validate(transaction(event_id="evt-003"))
    history = (
        ProcessedEvent(first, DecisionResponse(decision="allow"), accepted_at=0),
        ProcessedEvent(second, DecisionResponse(decision="block"), accepted_at=20),
    )

    features = extract_features(current, history, now=61)
    assert features == TransactionFeatures(
        amount_minor=250_000,
        prior_event_count=2,
        prior_avg_amount_minor=60_000,
        prior_max_amount_minor=70_000,
        prior_event_count_last_60s=1,
    )


def test_decide_builds_features_from_committed_session_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, TransactionFeatures] = {}

    def capture(
        event: Event, prior_events: tuple[ProcessedEvent, ...], *, now: float
    ) -> TransactionFeatures:
        features = extract_features(event, prior_events, now=now)
        calls[event.event_id] = features
        return features

    monkeypatch.setattr(event_processor, "extract_features", capture)
    first = transaction(event_id="evt-001", amount_minor=50_000)
    second = transaction(event_id="evt-002", amount_minor=70_000)
    third = transaction(event_id="evt-003")
    with TestClient(app) as client:
        now = 0.0
        monkeypatch.setattr(app.state.processor, "_clock", lambda: now)
        for now, payload in ((0, first), (20, second), (40, second), (60, third)):
            response = client.post("/decide", json=payload)
            assert (response.status_code, response.json()) == (200, {"decision": "allow"})

        events = app.state.processor._state.events
        assert {event_id: record.accepted_at for event_id, record in events.items()} == {
            "evt-001": 0,
            "evt-002": 20,
            "evt-003": 60,
        }
    assert calls["evt-001"] == TransactionFeatures(50_000, 0, None, None, 0)
    assert calls["evt-003"] == TransactionFeatures(250_000, 2, 60_000, 70_000, 2)


@pytest.mark.parametrize(
    ("now", "expected_recent"),
    [(60, 3), (60.001, 2), (80, 2), (80.001, 0)],
)
def test_recent_window_handles_equal_times_and_fractional_boundaries(
    now: float, expected_recent: int
) -> None:
    current = Event.model_validate(transaction(event_id="current", amount_minor=900_000))
    history = tuple(
        ProcessedEvent(
            Event.model_validate(transaction(event_id=event_id, amount_minor=amount)),
            DecisionResponse(decision=decision),
            accepted_at=accepted_at,
        )
        for event_id, amount, decision, accepted_at in (
            ("old", 50_000, "allow", 0),
            ("held", 1_000_000, "hold", 20),
            ("blocked", 5_000_000, "block", 20),
        )
    )

    features = extract_features(current, history, now=now)
    assert features.prior_event_count_last_60s == expected_recent
    assert features.prior_event_count == 3
    assert features.prior_avg_amount_minor == 6_050_000 // 3
    assert features.prior_max_amount_minor == 5_000_000
