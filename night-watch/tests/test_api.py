"""Exercise official HTTP response shapes and validation."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests import ACK, EVENT_FIELDS, MONEY_TYPES, event, ruleset, send, start


def test_health_and_session_start():
    with TestClient(create_app()) as client:
        assert client.get("/health").json() == {"status": "ok"}
        response = send(client, start())
        assert (response.status_code, response.json()) == (200, ACK)
        state = client.app.state.processor.sessions["S-1"]
        assert state.balances == {"A-1": 1000, "A-2": 200}
        assert state.customer_accounts == {"C-1": "A-1", "C-2": "A-2"}
        assert state.config.hold_capacity_per_hour == 5
        assert state.config.gap_timeout_ms == 100


@pytest.mark.parametrize("kind", [*EVENT_FIELDS, "RULES_UPDATE"])
def test_each_official_event_type(kind):
    with TestClient(create_app()) as client:
        send(client, start())
        payload = event(kind, **({"rules": ruleset()} if kind == "RULES_UPDATE" else {}))
        response = send(client, payload)
        assert response.status_code == 200
        if kind in MONEY_TYPES:
            body = response.json()
            assert body["decision"] == "APPROVE"
            assert body["balance_after"] == (
                1120 if kind in {"SALARY_CREDIT", "REMITTANCE_IN"} else 880
            )
            assert body["explanation"]
            assert body["matched_rules"] == body["actions"] == []
            assert body["reason_codes"] == ["NONE"]
            assert ("facts" in body) == (kind not in {"SALARY_CREDIT", "REMITTANCE_IN"})
        else:
            assert response.json() == ACK


@pytest.mark.parametrize("body", ["", "{", "[]", "null", '{"x": NaN}'])
def test_malformed_json(body):
    with TestClient(create_app()) as client:
        response = client.post("/decide", content=body)
        assert (response.status_code, response.json()) == (400, {"error": "MALFORMED_JSON"})


@pytest.mark.parametrize(
    ("kind", "changes", "error"),
    [
        ("UNLISTED", {}, "UNKNOWN_TYPE"),
        ("LOGIN", {"type": 1}, "INVALID_FIELD"),
        ("LOGIN", {"type": None}, "MISSING_FIELD"),
        ("LOGIN", {"device_id": None}, "MISSING_FIELD"),
        ("LOGIN", {"customer": None}, "MISSING_FIELD"),
        ("LOGIN", {"success": 1}, "INVALID_FIELD"),
        ("LOGIN", {"received_at": "2026-12-10T22:00:00+06:00"}, "INVALID_FIELD"),
        ("LOGIN", {"ts": "2026-12-10T22:30:01Z"}, "INVALID_FIELD"),
        ("LOGIN", {"ts": "2026-02-30T22:30:01+06:00"}, "INVALID_FIELD"),
        ("LOGIN", {"seq": True}, "INVALID_FIELD"),
        ("TRANSFER", {"amount": 0}, "INVALID_FIELD"),
        ("TRANSFER", {"amount": -1}, "INVALID_FIELD"),
        ("TRANSFER", {"amount": True}, "INVALID_FIELD"),
        ("TRANSFER", {"amount": "1"}, "INVALID_FIELD"),
        ("TRANSFER", {"amount": 1.0}, "INVALID_FIELD"),
        ("TRANSFER", {"rail": "INVALID"}, "INVALID_FIELD"),
        ("TRANSFER", {"account_id": "A-9"}, "UNKNOWN_ACCOUNT"),
        ("TRANSFER", {"account_id": "A-2"}, "INVALID_FIELD"),
        ("TRANSFER", {
            "counterparty": {"account_id": "A-9", "bank": "Byte City", "name": "X", "first_seen": None},
        }, "UNKNOWN_ACCOUNT"),
        ("TRANSFER", {
            "counterparty": {"account_id": "A-2", "bank": "Byte City", "name": "X"},
        }, "MISSING_FIELD"),
    ],
)
def test_invalid_event_does_not_consume_sequence(kind, changes, error):
    with TestClient(create_app()) as client:
        send(client, start())
        response = send(client, event(kind, **changes))
        assert (response.status_code, response.json()) == (400, {"error": error})
        assert send(client, event("LOGIN")).json() == ACK
        assert set(client.app.state.processor.sessions["S-1"].history) == {1, 2}


def test_missing_and_extra_fields():
    with TestClient(create_app()) as client:
        send(client, start())
        payload = event("LOGIN")
        del payload["device_id"]
        assert send(client, payload).json() == {"error": "MISSING_FIELD"}
        payload["device_id"] = "D-1"
        payload["extra"] = {"value": [0, None]}
        payload["customer"]["extra"] = "ignored"
        assert send(client, payload).json() == ACK
        history = client.app.state.processor.sessions["S-1"].history
        assert "extra" not in history[2].event.model_dump()
        assert "extra" not in history[2].event.customer.model_dump()


def test_unknown_session_and_start_sequence():
    with TestClient(create_app()) as client:
        response = send(client, event("LOGIN"))
        assert (response.status_code, response.json()) == (400, {"error": "UNKNOWN_SESSION"})
        assert send(client, event("LOGIN", 1)).json() == {"error": "INVALID_FIELD"}
        assert send(client, dict(start(), seq=2)).json() == {"error": "INVALID_FIELD"}
        assert not client.app.state.processor.sessions
