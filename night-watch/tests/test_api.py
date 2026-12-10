"""Test HTTP responses and request validation."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests import transaction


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
        transaction(event_id="  "),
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
def test_invalid_event(payload: dict[str, object]) -> None:
    with TestClient(app) as client:
        assert client.post("/decide", json=payload).status_code == 422
