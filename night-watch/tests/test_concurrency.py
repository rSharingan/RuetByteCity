"""Test simultaneous requests against the in-memory processor."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests import record_feature_history, transaction


@pytest.mark.parametrize("same_event", [True, False])
def test_simultaneous_transactions(
    same_event: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = record_feature_history(monkeypatch)
    event_ids = ("evt-001", "evt-001" if same_event else "evt-002")
    barrier = Barrier(2)

    with TestClient(app) as client:
        def send(event_id: str) -> tuple[int, dict[str, str]]:
            barrier.wait(timeout=5)
            response = client.post(
                "/decide", json=transaction(event_id=event_id, amount_minor=1_000_000)
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(send, event_ids))

        assert results == [(200, {"decision": "hold"})] * 2
        state = app.state.processor._state
        history = state.sessions["session-001"].event_ids
        assert sorted(history) == sorted(set(event_ids))
        assert set(state.events) == set(state.holds) == set(event_ids)
        assert calls == [
            (event_id, history[:index]) for index, event_id in enumerate(history)
        ]
