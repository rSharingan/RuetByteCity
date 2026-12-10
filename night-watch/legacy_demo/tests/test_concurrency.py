"""Test simultaneous requests against the in-memory processor."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from legacy_demo.app.main import app
from legacy_demo.tests import record_feature_history, transaction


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


def test_mixed_concurrent_retries_and_global_id_conflicts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = record_feature_history(monkeypatch)
    shared = transaction(event_id="shared", amount_minor=1_000_000)
    reused = transaction(
        event_id="shared", session_id="other-session", amount_minor=5_000_000
    )
    distinct = [
        transaction(event_id=f"event-{index}", session_id=f"session-{index % 2}")
        for index in range(6)
    ]
    requests = [shared, shared, reused, reused, *distinct]
    barrier = Barrier(len(requests))

    with TestClient(app) as client:
        def send(payload: dict[str, object]) -> tuple[int, dict[str, str]]:
            barrier.wait(timeout=5)
            response = client.post("/decide", json=payload)
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            results = list(pool.map(send, requests))

        state = app.state.processor._state
        winner = state.events["shared"]
        for payload, (status, body) in zip(requests, results, strict=True):
            if payload["event_id"] == "shared" and payload != winner.event.model_dump():
                assert status == 409
            else:
                event_id = payload["event_id"]
                assert status == 200
                assert body == state.events[event_id].response.model_dump()

        assert set(state.events) == {"shared", *(row["event_id"] for row in distinct)}
        assert set(state.holds) == ({"shared"} if winner.response.decision == "hold" else set())
        assert len(calls) == len(state.events)
        histories = dict(calls)
        for session in state.sessions.values():
            for index, event_id in enumerate(session.event_ids):
                assert histories[event_id] == session.event_ids[:index]


def test_concurrent_first_events_cannot_assign_two_accounts_to_one_session() -> None:
    barrier = Barrier(2)
    accounts = ("first-account", "second-account")
    with TestClient(app) as client:
        def send(account: str) -> int:
            barrier.wait(timeout=5)
            return client.post(
                "/decide", json=transaction(event_id=account, account_id=account)
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(send, accounts))

        assert sorted(statuses) == [200, 409]
        winner = accounts[statuses.index(200)]
        state = app.state.processor._state
        assert state.sessions["session-001"].account_id == winner
        assert state.sessions["session-001"].event_ids == (winner,)
        assert set(state.events) == {winner}
