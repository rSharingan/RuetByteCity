"""Night Watch tests and shared event builders."""

from datetime import UTC, datetime
import pytest

from legacy_demo.app.models.event import Event
from legacy_demo.app.services import event_processor
from legacy_demo.app.services.feature_engine import TransactionFeatures
from legacy_demo.app.services.history_manager import ProcessedEvent


def record_feature_history(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[str, tuple[str, ...]]]:
    """Record the history supplied to each real feature extraction."""
    calls: list[tuple[str, tuple[str, ...]]] = []
    extract_features = event_processor.extract_features

    def record(
        event: Event, prior_events: tuple[ProcessedEvent, ...], *, now: float
    ) -> TransactionFeatures:
        calls.append((event.event_id, tuple(record.event.event_id for record in prior_events)))
        return extract_features(event, prior_events, now=now)

    monkeypatch.setattr(event_processor, "extract_features", record)
    return calls


def transaction(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "event_id": "evt-001",
        "session_id": "session-001",
        "event_type": "transaction",
        "account_id": "account-001",
        "amount_minor": 250_000,
        "currency": "BDT",
    }
    return {**payload, **overrides}


def fraud_event(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "event_id": "evt-001",
        "session_id": "session-001",
        "event_type": "TRANSFER",
        "account_id": "account-001",
        "occurred_at": datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        "amount_minor": 250_000,
        "currency": "BDT",
    }
    return {**payload, **overrides}
