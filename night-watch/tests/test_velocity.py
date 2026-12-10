"""Test outgoing velocity facts and their sample fraud rule."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.models.event import Event
from app.services.event_processor import EventProcessor
from app.services.feature_engine import outgoing_count, resolve_facts
from app.services.rule_compiler import compile_rules
from app.services.rule_engine import evaluate_rules
from app.services.rule_parser import parse_rules
from tests import fraud_event

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

VELOCITY_RULE = {
    "id": "velocity",
    "priority": 10,
    "enabled": True,
    "when": {"fact": "f.out_count_10m", "operator": "gte", "value": 3},
    "then": {
        "decision": "HOLD",
        "reason": "ACCOUNT_TAKEOVER",
        "freeze": False,
        "stop": False,
    },
}

AMOUNT_RULES = (
    {
        "id": "decline-amount",
        "priority": 1,
        "minimum_amount": 5_000_000,
        "decision": "block",
    },
    {
        "id": "hold-amount",
        "priority": 2,
        "minimum_amount": 1_000_000,
        "decision": "hold",
    },
)


def event(
    event_id: str,
    *,
    minutes_ago: int = 1,
    event_type: str = "TRANSFER",
    account_id: str = "account-001",
    amount_minor: int = 250_000,
) -> Event:
    return Event.model_validate(
        fraud_event(
            event_id=event_id,
            session_id=f"session-{event_id}",
            event_type=event_type,
            account_id=account_id,
            occurred_at=NOW - timedelta(minutes=minutes_ago),
            amount_minor=amount_minor,
        )
    )


def current(**overrides: object) -> Event:
    return Event.model_validate(
        fraud_event(event_id="current", session_id="session-current", occurred_at=NOW, **overrides)
    )


@pytest.mark.parametrize(
    ("previous_count", "matches"), [(2, False), (3, True), (4, True)]
)
def test_velocity_threshold(previous_count: int, matches: bool) -> None:
    history = tuple(event(f"previous-{index}") for index in range(previous_count))
    facts = resolve_facts(current(), history)
    result = evaluate_rules(facts, compile_rules(parse_rules((VELOCITY_RULE,))))
    assert ("velocity" in result.matched_rule_ids) is matches


def test_time_window_is_inclusive_and_excludes_outside() -> None:
    subject = current()
    history = (
        event("inside", minutes_ago=9),
        event("boundary", minutes_ago=10),
        event("outside", minutes_ago=11),
    )
    assert outgoing_count(subject, history, 10) == 2


def test_upper_window_boundary_is_inclusive_but_current_event_is_excluded() -> None:
    subject = current()
    earlier_in_sequence = event("same-timestamp", minutes_ago=0)
    assert outgoing_count(subject, (earlier_in_sequence, subject), 10) == 1


@pytest.mark.parametrize(
    "event_type", ["TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"]
)
def test_each_outgoing_event_type_contributes(event_type: str) -> None:
    assert outgoing_count(current(), (event("prior", event_type=event_type),), 10) == 1


@pytest.mark.parametrize(
    "event_type", ["LOGIN", "SIM_SWAP", "DEVICE_CHANGE", "PROFILE_UPDATE"]
)
def test_non_outgoing_event_types_do_not_contribute(event_type: str) -> None:
    assert outgoing_count(current(), (event("prior", event_type=event_type),), 10) == 0


def test_account_isolation_current_exclusion_and_duplicate_exclusion() -> None:
    subject = current()
    same = event("same-account")
    other = event("other-account", account_id="account-002")
    assert outgoing_count(subject, (same, same, other, subject), 10) == 1


def test_processor_counts_only_previously_accepted_unique_events() -> None:
    processor = EventProcessor(compile_rules(parse_rules((VELOCITY_RULE,))))
    previous = tuple(event(f"prior-{index}") for index in range(3))
    for item in previous:
        assert processor.process(item).decision == "allow"
        assert processor.process(item).decision == "allow"

    response = processor.process(current())
    processed = processor._state.events["current"]
    assert response.decision == "hold"
    assert processed.evaluation is not None
    assert processed.evaluation.matched_rule_ids == ("velocity",)


@pytest.mark.parametrize(
    ("amount_minor", "expected_decision"),
    [
        pytest.param(250_000, "allow", id="previous-APPROVE"),
        pytest.param(1_000_000, "hold", id="previous-HOLD"),
        pytest.param(5_000_000, "block", id="previous-DECLINE"),
    ],
)
def test_processed_outgoing_event_counts_regardless_of_decision(
    amount_minor: int, expected_decision: str
) -> None:
    processor = EventProcessor(compile_rules(parse_rules(AMOUNT_RULES)))
    previous = event("previous", amount_minor=amount_minor)
    assert processor.process(previous).decision == expected_decision

    history = tuple(item.event for item in processor._state.events.values())
    assert outgoing_count(current(), history, 10) == 1


def test_duplicate_processed_event_is_counted_only_once() -> None:
    processor = EventProcessor(())
    previous = event("duplicate")
    assert processor.process(previous).decision == "allow"
    assert processor.process(previous).decision == "allow"

    history = tuple(item.event for item in processor._state.events.values())
    assert len(history) == 1
    assert outgoing_count(current(), history, 10) == 1


def test_invalid_event_never_enters_history() -> None:
    processor = EventProcessor(())
    with pytest.raises(ValidationError):
        Event.model_validate(fraud_event(event_type="transfer"))

    history = tuple(item.event for item in processor._state.events.values())
    assert history == ()
    assert outgoing_count(current(), history, 10) == 0


def test_unsupported_velocity_window_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported"):
        outgoing_count(current(), (), 5)


def test_iso_timestamp_and_official_timestamp_alias_are_accepted() -> None:
    parsed = Event.model_validate(
        fraud_event(
            occurred_at="2026-01-01T12:00:00Z",
        )
    )
    aliased_payload = fraud_event()
    aliased_payload["timestamp"] = aliased_payload.pop("occurred_at")
    aliased = Event.model_validate(aliased_payload)
    assert parsed.occurred_at == NOW
    assert aliased.occurred_at == NOW

