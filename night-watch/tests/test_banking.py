"""Test simulated actions, expiry, and failed state updates."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import event_processor
from tests import record_feature_history, transaction


def test_hold_expiry_and_retry() -> None:
    now = 100.0
    with TestClient(app) as client:
        processor = app.state.processor
        processor._clock = lambda: now
        held = transaction(amount_minor=1_000_000)
        blocked = transaction(event_id="evt-002", amount_minor=5_000_000)
        assert client.post("/decide", json=held).json() == {"decision": "hold"}
        assert client.post("/decide", json=blocked).json() == {"decision": "block"}
        assert set(processor._state.holds) == {"evt-001"}

        now = 399.0
        assert processor.is_hold_active("evt-001")
        now = 400.0
        assert not processor.is_hold_active("evt-001")
        assert client.post("/decide", json=held).json() == {"decision": "hold"}
        assert not processor.is_hold_active("evt-001")


def test_failed_commit_leaves_state_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = record_feature_history(monkeypatch)

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Simulated failure preparing the next state")

    with TestClient(app, raise_server_exceptions=False) as client:
        payload = transaction(amount_minor=1_000_000)
        processor = app.state.processor
        previous = processor._state
        with monkeypatch.context() as patch:
            patch.setattr(event_processor, "_State", fail)
            assert client.post("/decide", json=payload).status_code == 500

        assert processor._state is previous
        assert not (previous.sessions or previous.events or previous.holds)
        next_payload = transaction(event_id="evt-002")
        next_response = client.post("/decide", json=next_payload)
        assert (next_response.status_code, next_response.json()) == (200, {"decision": "allow"})
        assert calls == [("evt-001", ()), ("evt-002", ())]

        response = client.post("/decide", json=payload)
        assert (response.status_code, response.json()) == (200, {"decision": "hold"})
        assert calls[2:] == [("evt-001", ("evt-002",))]
