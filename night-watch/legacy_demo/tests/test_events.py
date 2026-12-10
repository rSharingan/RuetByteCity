"""Test session ordering, ownership, retries, and restart behavior."""

import pytest
from fastapi.testclient import TestClient

from legacy_demo.app.main import app
from legacy_demo.app.models.session import SessionState
from legacy_demo.app.services.history_manager import session_history
from legacy_demo.tests import record_feature_history, transaction


def test_new_session_has_empty_history() -> None:
    session = SessionState(session_id="new-session", account_id="account-001")

    assert session_history(session, {}) == ()


def test_session_history_preserves_commit_order_and_excludes_other_sessions() -> None:
    with TestClient(app) as client:
        for payload, decision in (
            (transaction(event_id="evt-003"), "allow"),
            (transaction(event_id="other", session_id="other-session"), "allow"),
            (transaction(event_id="evt-001", amount_minor=1_000_000), "hold"),
            (transaction(event_id="evt-002", amount_minor=5_000_000), "block"),
        ):
            response = client.post("/decide", json=payload)
            assert (response.status_code, response.json()) == (200, {"decision": decision})

        state = app.state.processor._state
        session = state.sessions["session-001"]
        events = dict(reversed(tuple(state.events.items())))
        history = session_history(session, events)

    assert history == (events["evt-003"], events["evt-001"], events["evt-002"])
    assert [record.response.decision for record in history] == ["allow", "hold", "block"]


def test_feature_history_ignores_retries_and_rejections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = record_feature_history(monkeypatch)
    first = transaction(event_id="evt-002", amount_minor=1_000_000)
    second = transaction(event_id="evt-001", amount_minor=5_000_000)
    with TestClient(app) as client:
        assert client.post("/decide", json=first).json() == {"decision": "hold"}
        assert client.post("/decide", json=second).json() == {"decision": "block"}
        other = transaction(event_id="other", session_id="other-session")
        assert client.post("/decide", json=other).status_code == 200
        assert calls == [("evt-002", ()), ("evt-001", ("evt-002",)), ("other", ())]

        retry = client.post("/decide", json=dict(reversed(list(second.items()))))
        assert (retry.status_code, retry.json()) == (200, {"decision": "block"})

        malformed = transaction(event_id="invalid", amount_minor=0)
        assert client.post("/decide", json=malformed).status_code == 422
        assert client.post("/decide", json={**first, "amount_minor": 10}).status_code == 409
        conflicting_id = {**first, "session_id": "other-session"}
        assert client.post("/decide", json=conflicting_id).status_code == 409
        wrong_account = transaction(event_id="wrong-account", account_id="another-account")
        assert client.post("/decide", json=wrong_account).status_code == 409
        assert len(calls) == 3

        response = client.post("/decide", json=transaction(event_id="evt-003"))
        assert (response.status_code, response.json()) == (200, {"decision": "allow"})
        assert calls[3:] == [("evt-003", ("evt-002", "evt-001"))]
        state = app.state.processor._state
        assert set(state.sessions) == {"session-001", "other-session"}
        assert state.sessions["session-001"].event_ids == ("evt-002", "evt-001", "evt-003")
        assert set(state.events) == {"evt-001", "evt-002", "evt-003", "other"}


def test_new_app_lifespan_starts_with_empty_state() -> None:
    with TestClient(app) as client:
        assert client.post("/decide", json=transaction()).status_code == 200

    with TestClient(app) as client:
        replacement = transaction(account_id="new-account", amount_minor=5_000_000)
        response = client.post("/decide", json=replacement)
        assert (response.status_code, response.json()) == (200, {"decision": "block"})
