"""Test HTTP responses and request validation."""

import pytest
from fastapi.testclient import TestClient

from legacy_demo.app.main import app
from legacy_demo.tests import transaction


def test_health_and_allow() -> None:
    with TestClient(app) as client:
        health = client.get("/health")
        response = client.post("/decide", json=transaction())
    assert (health.status_code, health.json()) == (200, {"status": "ok"})
    assert (response.status_code, response.json()) == (200, {"decision": "allow"})


@pytest.mark.parametrize(
    "payload",
    [
        {},
        [],
        None,
        transaction(event_id="  "),
        transaction(event_id="\u2003\t"),
        transaction(session_id=""),
        transaction(account_id=123),
        transaction(amount_minor=0),
        transaction(amount_minor=-1),
        transaction(amount_minor="100"),
        transaction(amount_minor=100.0),
        transaction(amount_minor=True),
        transaction(currency="USD"),
        transaction(event_type="login"),
        transaction(unknown_field="unexpected"),
    ],
)
def test_invalid_event(payload: object) -> None:
    with TestClient(app) as client:
        assert client.post("/decide", json=payload).status_code == 422


def test_malformed_json_does_not_reserve_event_id() -> None:
    with TestClient(app) as client:
        invalid = client.post(
            "/decide",
            content='{"event_id":"evt-001",',
            headers={"Content-Type": "application/json"},
        )
        assert invalid.status_code == 422
        response = client.post("/decide", json=transaction())
        assert (response.status_code, response.json()) == (200, {"decision": "allow"})


def test_large_integer_amounts_are_kept_exact() -> None:
    amount = 10**350
    with TestClient(app) as client:
        for event_id, value in (("evt-001", amount), ("evt-002", amount + 1)):
            response = client.post(
                "/decide", json=transaction(event_id=event_id, amount_minor=value)
            )
            assert (response.status_code, response.json()) == (200, {"decision": "block"})
        assert app.state.processor._state.events["evt-002"].event.amount_minor == amount + 1
