"""Specification-shaped compatibility tests for the scoped Task 2 work."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from legacy_demo.app.main import app
from legacy_demo.app.models.event import Event
from legacy_demo.app.services.event_processor import EventProcessor
from legacy_demo.app.services.feature_engine import outgoing_count, resolve_facts
from legacy_demo.app.services.rule_compiler import compile_rules
from legacy_demo.app.services.rule_engine import evaluate_condition, evaluate_rules
from legacy_demo.app.services.rule_parser import (
    FactCondition,
    parse_condition,
    parse_english_rule,
    parse_rules,
)

BDT = timezone(timedelta(hours=6))
NOW = datetime(2026, 12, 10, 23, 20, tzinfo=BDT)


def official_event(
    seq: int,
    *,
    event_type: str = "TRANSFER",
    session_id: str = "S-OFFICIAL",
    account_id: str = "A-113",
    occurred_at: datetime | None = None,
    amount: int = 15000,
) -> Event:
    ts = occurred_at or NOW
    payload: dict[str, object] = {
        "session_id": session_id,
        "seq": seq,
        "type": event_type,
        "ts": ts.isoformat(),
        "received_at": (ts + timedelta(seconds=1)).isoformat(),
        "customer": {
            "id": "C-113",
            "segment": "SALARIED",
            "age_band": "26-35",
            "account_age_days": 1460,
            "last_active_days": 1,
            "avg_monthly_out": 30000,
            "home_geo": "Rajshahi",
        },
        "account_id": account_id,
        "amount": amount,
    }
    type_fields: dict[str, dict[str, object]] = {
        "TRANSFER": {
            "rail": "NPSB",
            "device_id": "D-ff02",
            "geo": "Dhaka",
            "counterparty": {
                "account_id": "X-771",
                "bank": "Eastern Bank",
                "name": "Rakib Traders",
                "first_seen": None,
            },
            "memo": "invest bonus",
        },
        "MFS_CASHOUT": {"agent_id": "AG-1", "geo": "Dhaka", "memo": None},
        "CARD_TXN": {
            "card_id": "CARD-1",
            "merchant": {"id": "M-1", "category": "GROCERY", "country": "BD"},
            "entry_mode": "POS",
        },
        "BILL_PAY": {"biller_category": "ELECTRICITY"},
    }
    payload.update(type_fields[event_type])
    return Event.model_validate(payload)


VELOCITY_DEFINITION = {
    "id": "R-ATO-VELOCITY",
    "priority": 10,
    "enabled": True,
    "when": {"fact": "f.out_count_10m", "op": "gte", "value": 3},
    "then": {
        "decision": "HOLD",
        "reason": "ACCOUNT_TAKEOVER",
        "freeze": False,
        "stop": False,
    },
}


def test_official_transfer_fields_and_amount_fact_are_accepted() -> None:
    event = official_event(2)
    assert event.event_id is None
    assert event.event_type == "TRANSFER"
    assert event.occurred_at == NOW
    assert event.history_key == "S-OFFICIAL:2"
    assert resolve_facts(event, ())["event.amount"] == 15000


@pytest.mark.parametrize(
    "event_type", ["TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"]
)
def test_all_official_outgoing_types_count(event_type: str) -> None:
    current = official_event(5)
    previous = official_event(2, event_type=event_type, occurred_at=NOW - timedelta(minutes=1))
    assert outgoing_count(current, (previous,), 10) == 1


def test_official_velocity_filters_account_window_current_and_duplicates() -> None:
    current = official_event(10)
    history = (
        official_event(2, occurred_at=NOW - timedelta(minutes=10)),
        official_event(3, occurred_at=NOW),
        official_event(4, occurred_at=NOW - timedelta(minutes=10, seconds=1)),
        official_event(5, account_id="A-OTHER", occurred_at=NOW - timedelta(minutes=1)),
        current,
    )
    assert outgoing_count(current, (*history, history[0]), 10) == 2


@pytest.mark.parametrize(
    ("amount", "expected_decision"),
    [(50, "allow"), (150, "hold"), (600, "block")],
    ids=["previous-APPROVE", "previous-HOLD", "previous-DECLINE"],
)
def test_official_history_counts_regardless_of_prior_decision(
    amount: int, expected_decision: str
) -> None:
    rules = compile_rules(
        parse_rules(
            (
                {
                    "id": "decline",
                    "priority": 1,
                    "enabled": True,
                    "when": {"fact": "event.amount", "op": "gte", "value": 500},
                    "then": {"decision": "DECLINE", "reason": "NONE", "stop": True},
                },
                {
                    "id": "hold",
                    "priority": 2,
                    "enabled": True,
                    "when": {"fact": "event.amount", "op": "gte", "value": 100},
                    "then": {"decision": "HOLD", "reason": "NONE", "stop": True},
                },
            )
        )
    )
    processor = EventProcessor(rules)
    previous = official_event(2, amount=amount, occurred_at=NOW - timedelta(minutes=1))
    assert processor.process(previous).decision == expected_decision
    history = tuple(record.event for record in processor._state.events.values())
    assert outgoing_count(official_event(3), history, 10) == 1


def test_official_duplicate_is_stored_once_and_invalid_event_is_not_stored() -> None:
    processor = EventProcessor(())
    previous = official_event(2, occurred_at=NOW - timedelta(minutes=1))
    assert processor.process(previous).decision == "allow"
    assert processor.process(previous).decision == "allow"
    assert tuple(processor._state.events) == ("S-OFFICIAL:2",)

    invalid = previous.model_dump()
    invalid.pop("account_id")
    with pytest.raises(ValidationError):
        Event.model_validate(invalid)
    assert tuple(processor._state.events) == ("S-OFFICIAL:2",)


@pytest.mark.parametrize(("count", "matches"), [(2, False), (3, True), (4, True)])
def test_official_velocity_threshold(count: int, matches: bool) -> None:
    rule = compile_rules(parse_rules((VELOCITY_DEFINITION,)))
    result = evaluate_rules({"f.out_count_10m": count}, rule)
    assert (result.matched_rule_ids == ("R-ATO-VELOCITY",)) is matches
    assert result.decision == ("hold" if matches else "allow")
    assert result.reason_codes == (("ACCOUNT_TAKEOVER",) if matches else ())


@pytest.mark.parametrize(
    "text",
    [
        (
            "If the account has already made 3 or more outgoing payments "
            "(a transfer, MFS cash-out, card payment or bill payment) in the "
            "10 minutes before this one, then hold it for the analysts as an "
            "account takeover, and keep checking the rest."
        ),
        (
            "Hold it for the analysts as an account takeover when this account "
            "already made at least 3 outgoing payments (a transfer, MFS cash-out, "
            "card payment or bill payment) in the 10 minutes before this event, "
            "and keep checking the rest."
        ),
    ],
)
def test_official_velocity_english_phrasings_compile(text: str) -> None:
    rule = parse_english_rule(
        SimpleNamespace(id="R-ATO-VELOCITY", priority=10, enabled=True, text=text)
    )
    assert rule.condition == FactCondition("f.out_count_10m", "gte", 3)
    assert (rule.decision, rule.reason, rule.freeze, rule.stop) == (
        "hold",
        "ACCOUNT_TAKEOVER",
        False,
        False,
    )


@pytest.mark.parametrize(
    ("condition", "facts", "expected"),
    [
        ({"fact": "x", "op": "eq", "value": 1}, {"x": 1}, True),
        ({"fact": "x", "op": "eq", "value": 1}, {"x": True}, False),
        ({"fact": "x", "op": "neq", "value": 1}, {"x": 2}, True),
        ({"fact": "x", "op": "neq", "value": 1}, {}, False),
        ({"fact": "x", "op": "gt", "value": 2}, {"x": 3}, True),
        ({"fact": "x", "op": "gte", "value": 3}, {"x": 3}, True),
        ({"fact": "x", "op": "lt", "value": 3}, {"x": 2}, True),
        ({"fact": "x", "op": "lte", "value": 3}, {"x": 3}, True),
        ({"fact": "x", "op": "in", "value": ["BD", "IN"]}, {"x": "BD"}, True),
        ({"fact": "x", "op": "not_in", "value": [True]}, {"x": 1}, True),
        (
            {"fact": "x", "op": "contains_any", "value": ["café"]},
            {"x": "CAFE\u0301 PAYMENT"},
            True,
        ),
        ({"fact": "x", "op": "is_missing", "value": "ignored"}, {"x": None}, True),
        ({"fact": "x", "op": "is_missing", "value": None}, {}, True),
    ],
)
def test_all_official_operators_use_strict_json_and_missing_semantics(
    condition: dict[str, object], facts: dict[str, object], expected: bool
) -> None:
    assert evaluate_condition(parse_condition(condition), facts) is expected


def test_recursive_all_any_not_and_empty_group_semantics() -> None:
    condition = parse_condition(
        {
            "all": [
                {"fact": "velocity", "op": "gte", "value": 3},
                {
                    "not": {
                        "any": [
                            {"fact": "country", "op": "eq", "value": "BD"},
                            {"fact": "memo", "op": "is_missing", "value": None},
                        ]
                    }
                },
                {"all": []},
            ]
        }
    )
    assert evaluate_condition(
        condition, {"velocity": 3, "country": "US", "memo": "invoice"}
    )
    assert evaluate_condition(parse_condition({"any": []}), {}) is False


def test_official_amount_and_velocity_overlap_keeps_first_match_and_order() -> None:
    definitions = (
        {
            **VELOCITY_DEFINITION,
            "priority": 10,
        },
        {
            "id": "R-AMOUNT",
            "priority": 20,
            "enabled": True,
            "when": {"fact": "event.amount", "op": "gte", "value": 10000},
            "then": {
                "decision": "DECLINE",
                "reason": "MULE_ACTIVITY",
                "freeze": False,
                "stop": True,
            },
        },
    )
    result = evaluate_rules(
        {"f.out_count_10m": 3, "event.amount": 15000},
        compile_rules(parse_rules(definitions)),
    )
    assert result.matched_rule_ids == ("R-ATO-VELOCITY", "R-AMOUNT")
    assert result.reason_codes == ("ACCOUNT_TAKEOVER", "MULE_ACTIVITY")
    assert result.decision == "hold"


def test_official_events_are_session_isolated() -> None:
    processor = EventProcessor(compile_rules(parse_rules((VELOCITY_DEFINITION,))))
    for seq in (2, 3, 4):
        assert processor.process(
            official_event(seq, session_id="S-A", occurred_at=NOW - timedelta(minutes=1))
        ).decision == "allow"
    result = processor.process(official_event(2, session_id="S-B"))
    assert result.decision == "allow"
    processed = processor._state.events["S-B:2"]
    assert processed.evaluation is not None
    assert processed.evaluation.matched_rule_ids == ()


def test_raw_official_transfer_payload_runs_through_session_rule_engine() -> None:
    velocity_text = (
        "If the account has already made 3 or more outgoing payments "
        "(a transfer, MFS cash-out, card payment or bill payment) in the "
        "10 minutes before this one, then hold it for the analysts as an "
        "account takeover, and keep checking the rest."
    )
    start = {
        "session_id": "S-API-OFFICIAL",
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-12-10T23:15:00+06:00",
        "received_at": "2026-12-10T23:15:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T06:00:00+06:00",
            "hold_capacity_per_hour": 100,
            "gap_timeout_ms": 1500,
            "accounts": [
                {"account_id": "A-113", "customer_id": "C-113", "balance": 100000}
            ],
            "rules": {
                "version": "R-TASK-2",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [
                    {
                        "id": "R-ATO-VELOCITY",
                        "priority": 10,
                        "enabled": True,
                        "text": velocity_text,
                    }
                ],
            },
        },
    }

    def transfer(seq: int) -> dict[str, object]:
        event = official_event(
            seq,
            session_id="S-API-OFFICIAL",
            occurred_at=NOW + timedelta(seconds=seq),
        )
        payload = event.model_dump(
            mode="json",
            exclude={"event_id", "event_type", "occurred_at", "amount_minor", "currency"},
        )
        payload.update({"type": "TRANSFER", "ts": event.occurred_at.isoformat()})
        return payload

    with TestClient(app) as client:
        assert client.post("/decide", json=start).status_code == 200
        for seq in (2, 3, 4):
            assert client.post("/decide", json=transfer(seq)).json() == {"decision": "allow"}
        response = client.post("/decide", json=transfer(5))
        assert response.json() == {"decision": "hold"}

        processed = app.state.processor._state.events["S-API-OFFICIAL:5"]
        assert processed.evaluation is not None
        assert processed.evaluation.matched_rule_ids == ("R-ATO-VELOCITY",)
        assert processed.evaluation.reason_codes == ("ACCOUNT_TAKEOVER",)
