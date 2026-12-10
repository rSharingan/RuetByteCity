"""Test session ordering, ownership, retries, and restart behavior."""

from fastapi.testclient import TestClient

from app.main import app
from tests import transaction


def test_order_retries_and_conflicts() -> None:
    first = transaction()
    second = transaction(event_id="evt-002", amount_minor=5_000_000)
    with TestClient(app) as client:
        assert client.post("/decide", json=first).json() == {"decision": "allow"}
        assert client.post("/decide", json=second).json() == {"decision": "block"}
        retry = client.post("/decide", json=dict(reversed(list(second.items()))))
        assert (retry.status_code, retry.json()) == (200, {"decision": "block"})

        assert client.post("/decide", json={**first, "amount_minor": 10}).status_code == 409
        conflicting_id = {**first, "session_id": "other-session"}
        assert client.post("/decide", json=conflicting_id).status_code == 409
        wrong_account = transaction(event_id="evt-003", account_id="another-account")
        assert client.post("/decide", json=wrong_account).status_code == 409

        state = app.state.processor._state
        assert set(state.sessions) == {"session-001"}
        assert state.sessions["session-001"].event_ids == ("evt-001", "evt-002")
        assert set(state.events) == {"evt-001", "evt-002"}


def test_new_app_lifespan_starts_with_empty_state() -> None:
    with TestClient(app) as client:
        assert client.post("/decide", json=transaction()).status_code == 200

    with TestClient(app) as client:
        replacement = transaction(account_id="new-account", amount_minor=5_000_000)
        response = client.post("/decide", json=replacement)
        assert (response.status_code, response.json()) == (200, {"decision": "block"})
