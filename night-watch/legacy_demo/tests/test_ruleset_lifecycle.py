"""Test SESSION_START and RULES_UPDATE lifecycle semantics."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient

from legacy_demo.app.main import app
from legacy_demo.tests import fraud_event

ACK = {
    "decision": "ACK",
    "reason_codes": ["NONE"],
    "matched_rules": [],
    "actions": [],
}
VELOCITY_TEXT = (
    "If the account has already made 3 or more outgoing payments "
    "(a transfer, MFS cash-out, card payment or bill payment) in the "
    "10 minutes before this one, then hold it for the analysts as an "
    "account takeover, and keep checking the rest."
)
AMOUNT_TEXT = (
    "If the transaction amount is BDT 10,000 or more, then hold it for "
    "analyst review as a large amount."
)


def ruleset(
    version: str,
    *texts: tuple[str, str, int],
    default_decision: str = "APPROVE",
    default_reason: str = "NONE",
) -> dict[str, object]:
    return {
        "version": version,
        "default": {"decision": default_decision, "reason": default_reason},
        "rules": [
            {
                "id": rule_id,
                "priority": priority,
                "enabled": True,
                "text": text,
            }
            for rule_id, text, priority in texts
        ],
    }


def session_start(
    session_id: str,
    definition: dict[str, object],
    *,
    seq: int = 0,
    account_id: str | None = None,
) -> dict[str, object]:
    account_id = account_id or f"account-{session_id}"
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "SESSION_START",
        "ts": "2026-01-01T12:00:00Z",
        "received_at": "2026-01-01T12:00:00Z",
        "config": {
            "night_start": "22:00",
            "night_end": "06:00",
            "hold_capacity_per_hour": 100,
            "gap_timeout_ms": 5_000,
            "accounts": [
                {
                    "account_id": account_id,
                    "customer_id": f"customer-{session_id}",
                    "balance": 10_000_000,
                }
            ],
            "rules": definition,
        },
    }


def rules_update(
    session_id: str, seq: int, definition: dict[str, object]
) -> dict[str, object]:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "RULES_UPDATE",
        "ts": "2026-01-01T12:02:00Z",
        "received_at": "2026-01-01T12:02:00Z",
        "rules": definition,
    }


def transaction(
    session_id: str,
    seq: int,
    *,
    event_id: str,
    account_id: str | None = None,
    amount_minor: int = 250_000,
    minute: int | None = None,
) -> dict[str, object]:
    minute = seq if minute is None else minute
    return fraud_event(
        event_id=event_id,
        session_id=session_id,
        seq=seq,
        event_type="TRANSFER",
        account_id=account_id or f"account-{session_id}",
        occurred_at=f"2026-01-01T12:{minute:02d}:00Z",
        amount_minor=amount_minor,
    )


def test_session_start_ack_compiles_rules_and_drives_events() -> None:
    initial = ruleset("R-1", ("R-AMOUNT", AMOUNT_TEXT, 10))
    with TestClient(app) as client:
        response = client.post("/decide", json=session_start("one", initial))
        assert (response.status_code, response.json()) == (200, ACK)

        state = app.state.processor._state.sessions["one"]
        assert state.active_ruleset_version == "R-1"
        assert tuple(rule.id for rule in state.active_rules) == ("R-AMOUNT",)
        decision = client.post(
            "/decide",
            json=transaction(
                "one", 1, event_id="one-1", amount_minor=1_000_000
            ),
        )
        assert decision.json() == {"decision": "hold"}


def test_sessions_use_independent_initial_rulesets() -> None:
    amount_rules = ruleset("A-1", ("R-AMOUNT", AMOUNT_TEXT, 10))
    approve_rules = ruleset("B-1")
    with TestClient(app) as client:
        assert client.post("/decide", json=session_start("a", amount_rules)).json() == ACK
        assert client.post("/decide", json=session_start("b", approve_rules)).json() == ACK
        a = client.post(
            "/decide",
            json=transaction("a", 1, event_id="a-1", amount_minor=1_000_000),
        )
        b = client.post(
            "/decide",
            json=transaction("b", 1, event_id="b-1", amount_minor=1_000_000),
        )
        assert (a.json(), b.json()) == (
            {"decision": "hold"},
            {"decision": "allow"},
        )
        state = app.state.processor._state
        assert state.sessions["a"].event_ids == ("a-1",)
        assert state.sessions["b"].event_ids == ("b-1",)


def test_concurrent_session_starts_remain_isolated() -> None:
    barrier = Barrier(2)
    payloads = (
        session_start("concurrent-a", ruleset("A-1")),
        session_start("concurrent-b", ruleset("B-1")),
    )
    with TestClient(app) as client:
        def send(payload: dict[str, object]) -> tuple[int, dict[str, object]]:
            barrier.wait(timeout=5)
            response = client.post("/decide", json=payload)
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(send, payloads))

        assert results == [(200, ACK), (200, ACK)]
        sessions = app.state.processor._state.sessions
        assert set(sessions) == {"concurrent-a", "concurrent-b"}
        assert sessions["concurrent-a"].active_ruleset_version == "A-1"
        assert sessions["concurrent-b"].active_ruleset_version == "B-1"


def test_rules_update_replaces_rules_without_resetting_state() -> None:
    initial = ruleset("R-1", ("R-AMOUNT", AMOUNT_TEXT, 10))
    replacement = ruleset("R-2", ("R-VELOCITY", VELOCITY_TEXT, 10))
    with TestClient(app) as client:
        client.post("/decide", json=session_start("night", initial))
        original = transaction(
            "night", 1, event_id="before", amount_minor=1_000_000
        )
        assert client.post("/decide", json=original).json() == {"decision": "hold"}
        before = app.state.processor._state.sessions["night"]
        accounts = before.accounts
        holds = dict(app.state.processor._state.holds)

        update = client.post(
            "/decide", json=rules_update("night", 2, replacement)
        )
        assert (update.status_code, update.json()) == (200, ACK)
        updated = app.state.processor._state.sessions["night"]
        assert updated.active_ruleset_version == "R-2"
        assert tuple(rule.id for rule in updated.active_rules) == ("R-VELOCITY",)
        assert updated.event_ids == ("before",)
        assert updated.accounts == accounts
        assert app.state.processor._state.holds == holds

        after = transaction(
            "night", 3, event_id="after", amount_minor=1_000_000
        )
        assert client.post("/decide", json=after).json() == {"decision": "allow"}
        assert client.post("/decide", json=original).json() == {"decision": "hold"}


def test_update_is_isolated_to_its_session() -> None:
    amount_rules = ruleset("R-1", ("R-AMOUNT", AMOUNT_TEXT, 10))
    decline_default = ruleset(
        "R-2", default_decision="DECLINE", default_reason="UPDATED_DEFAULT"
    )
    with TestClient(app) as client:
        client.post("/decide", json=session_start("a", amount_rules))
        client.post("/decide", json=session_start("b", amount_rules))
        client.post("/decide", json=rules_update("a", 1, decline_default))

        a = client.post("/decide", json=transaction("a", 2, event_id="a-2"))
        b = client.post("/decide", json=transaction("b", 1, event_id="b-1"))
        assert (a.json(), b.json()) == (
            {"decision": "block"},
            {"decision": "allow"},
        )
        state = app.state.processor._state.sessions
        assert state["a"].active_ruleset_version == "R-2"
        assert state["b"].active_ruleset_version == "R-1"


def test_failed_session_start_keeps_session_and_uses_default() -> None:
    invalid = ruleset(
        "BAD-1",
        ("R-BAD", "This is not a valid fraud rule.", 10),
        default_decision="DECLINE",
        default_reason="SAFE_DEFAULT",
    )
    payload = session_start("failed-start", invalid)
    with TestClient(app) as client:
        first = client.post("/decide", json=payload)
        duplicate = client.post("/decide", json=payload)
        assert (first.status_code, first.json()) == (
            422,
            {"error": "COMPILATION_FAILED"},
        )
        assert (duplicate.status_code, duplicate.json()) == (
            first.status_code,
            first.json(),
        )
        session = app.state.processor._state.sessions["failed-start"]
        assert session.config is not None
        assert session.active_rules == ()
        assert session.default_reason == "SAFE_DEFAULT"
        later = client.post(
            "/decide",
            json=transaction("failed-start", 1, event_id="failed-start-1"),
        )
        assert later.json() == {"decision": "block"}


def test_failed_update_is_atomic_consumes_sequence_and_is_idempotent() -> None:
    initial = ruleset("R-1", ("R-AMOUNT", AMOUNT_TEXT, 10))
    invalid = ruleset("BAD-2", ("R-BAD", "Invalid English.", 10))
    payload = rules_update("failed-update", 1, invalid)
    with TestClient(app) as client:
        client.post("/decide", json=session_start("failed-update", initial))
        first = client.post("/decide", json=payload)
        duplicate = client.post("/decide", json=payload)
        assert (first.status_code, first.json()) == (
            422,
            {"error": "COMPILATION_FAILED"},
        )
        assert (duplicate.status_code, duplicate.json()) == (
            first.status_code,
            first.json(),
        )
        session = app.state.processor._state.sessions["failed-update"]
        assert session.active_ruleset_version == "R-1"
        assert session.next_seq == 2
        decision = client.post(
            "/decide",
            json=transaction(
                "failed-update", 2, event_id="after-failure", amount_minor=1_000_000
            ),
        )
        assert decision.json() == {"decision": "hold"}


def test_velocity_after_update_reads_pre_update_history() -> None:
    initial = ruleset("R-1")
    replacement = ruleset("R-2", ("R-ATO-01", VELOCITY_TEXT, 10))
    with TestClient(app) as client:
        client.post("/decide", json=session_start("velocity", initial))
        for seq in (1, 2, 3):
            response = client.post(
                "/decide",
                json=transaction(
                    "velocity", seq, event_id=f"velocity-{seq}", minute=seq
                ),
            )
            assert response.json() == {"decision": "allow"}

        client.post("/decide", json=rules_update("velocity", 4, replacement))
        current = client.post(
            "/decide",
            json=transaction("velocity", 5, event_id="velocity-current", minute=5),
        )
        assert current.json() == {"decision": "hold"}
        processed = app.state.processor._state.events["velocity-current"]
        assert processed.evaluation is not None
        assert processed.evaluation.matched_rule_ids == ("R-ATO-01",)
        assert app.state.processor._state.sessions["velocity"].event_ids == (
            "velocity-1",
            "velocity-2",
            "velocity-3",
            "velocity-current",
        )


def test_future_update_waits_for_missing_sequence_position() -> None:
    initial = ruleset("R-1")
    replacement = ruleset(
        "R-2", default_decision="DECLINE", default_reason="NEW_DEFAULT"
    )
    update_payload = rules_update("ordered", 2, replacement)
    with TestClient(app) as client:
        start_payload = session_start("ordered", initial)
        assert client.post("/decide", json=start_payload).json() == ACK
        assert client.post("/decide", json=start_payload).json() == ACK
        assert client.post("/decide", json=update_payload).json() == ACK

        session = app.state.processor._state.sessions["ordered"]
        assert (session.active_ruleset_version, session.next_seq) == ("R-1", 1)
        missing = client.post(
            "/decide", json=transaction("ordered", 1, event_id="ordered-1")
        )
        assert missing.json() == {"decision": "allow"}
        session = app.state.processor._state.sessions["ordered"]
        assert (session.active_ruleset_version, session.next_seq) == ("R-2", 3)

        after = client.post(
            "/decide", json=transaction("ordered", 3, event_id="ordered-3")
        )
        assert after.json() == {"decision": "block"}
        latest = rules_update("ordered", 4, ruleset("R-3"))
        assert client.post("/decide", json=latest).json() == ACK
        assert client.post("/decide", json=update_payload).json() == ACK
        assert app.state.processor._state.sessions["ordered"].active_ruleset_version == "R-3"


def test_same_sequence_with_different_control_payload_conflicts() -> None:
    initial = ruleset("R-1")
    first_update = rules_update("conflict", 1, ruleset("R-2"))
    other_update = rules_update("conflict", 1, ruleset("R-3"))
    with TestClient(app) as client:
        client.post("/decide", json=session_start("conflict", initial))
        assert client.post("/decide", json=first_update).status_code == 200
        assert client.post("/decide", json=other_update).status_code == 409
