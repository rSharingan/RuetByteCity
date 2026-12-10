"""Exercise replay, sequence gaps and night isolation."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.rule_compiler import DefaultOnlyCompiler
from tests import ACK, event, ruleset, send, start


def test_exact_original_response_after_update_and_session_end():
    with TestClient(create_app()) as client:
        opening = send(client, start())
        request = event("TRANSFER", memo="")
        original = send(client, request)
        assert original.json()["decision"] == "APPROVE"
        assert send(client, event("RULES_UPDATE", 3, rules=ruleset("DECLINE"))).json() == ACK
        assert send(client, event("TRANSFER", 4)).json()["decision"] == "DECLINE"
        end = event("SESSION_END", 5)
        end_response = send(client, end)
        assert end_response.json() == ACK
        for _ in range(3):
            replay = send(client, dict(reversed(list(request.items()))))
            assert (replay.status_code, replay.content) == (original.status_code, original.content)
        assert send(client, start()).content == opening.content
        assert send(client, end).content == end_response.content
        conflict = send(client, dict(request, memo=None))
        assert (conflict.status_code, conflict.json()) == (409, {"error": "PAYLOAD_MISMATCH"})
        assert send(client, dict(request, amount=0)).json() == {"error": "PAYLOAD_MISMATCH"}
        assert send(client, event("LOGIN", 6)).json() == {"error": "INVALID_FIELD"}
        assert tuple(client.app.state.processor.sessions["S-1"].history) == (1, 2, 3, 4, 5)


def test_canonical_payload_preserves_types_and_unknown_values():
    with TestClient(create_app()) as client:
        send(client, start())
        original = event("LOGIN", ignored={"a": 1, "b": True})
        assert send(client, original).json() == ACK
        assert send(client, dict(original, ignored={"b": True, "a": 1})).json() == ACK
        assert send(client, dict(original, ignored={"a": True, "b": 1})).json() == {
            "error": "PAYLOAD_MISMATCH"
        }


def test_fractional_unknown_values_retain_decimal_precision():
    import json

    with TestClient(create_app()) as client:
        send(client, start())
        base = json.dumps(event("LOGIN", ignored="NUMBER"))
        original = base.replace('"NUMBER"', "0.100000000000000001")
        different = base.replace('"NUMBER"', "0.100000000000000002")
        assert client.post("/decide", content=original).json() == ACK
        assert client.post("/decide", content=different).status_code == 409


def test_gap_timeout_then_stale_seq():
    with TestClient(create_app()) as client:
        send(client, start(gap=15))
        assert send(client, event("LOGIN", 4)).json() == ACK
        response = send(client, event("LOGIN", 3))
        assert (response.status_code, response.json()) == (409, {"error": "STALE_SEQ"})
        assert send(client, event("LOGIN", 2)).json() == {"error": "STALE_SEQ"}
        state = client.app.state.processor.sessions["S-1"]
        assert tuple(state.history) == (1, 4)
        assert state.expected_seq == 5


def test_sessions_have_independent_accounts_and_identical_sequence_numbers():
    with TestClient(create_app()) as client:
        for name, opening in [("S-1", 1000), ("S-2", 50)]:
            assert send(client, start(name, opening=opening)).json() == ACK
        assert send(client, event("TRANSFER")).json()["balance_after"] == 880
        other = send(client, event("TRANSFER", session="S-2")).json()
        assert other["balance_after"] == 50
        assert other["reason_codes"] == ["INSUFFICIENT_FUNDS"]
        states = client.app.state.processor.sessions
        assert states["S-1"].changed is not states["S-2"].changed
        assert states["S-1"].accounts is not states["S-2"].accounts
        assert set(states["S-1"].history) == set(states["S-2"].history) == {1, 2}


def test_restart_starts_with_empty_state():
    app = create_app()
    with TestClient(app) as client:
        assert send(client, start()).json() == ACK
    with TestClient(app) as client:
        assert send(client, event("LOGIN")).json() == {"error": "UNKNOWN_SESSION"}


@pytest.mark.parametrize("kind", ["SESSION_START", "RULES_UPDATE"])
def test_compilation_failure_consumes_seq_and_is_replayed(kind):
    with TestClient(create_app(compiler=DefaultOnlyCompiler())) as client:
        unavailable = ruleset("HOLD", enabled=True)
        if kind == "SESSION_START":
            payload = start(rules=unavailable)
            next_seq = 2
            expected = "HOLD"
        else:
            send(client, start())
            payload = event(kind, rules=unavailable)
            next_seq = 3
            expected = "APPROVE"
        failure = send(client, payload)
        assert (failure.status_code, failure.json()) == (422, {"error": "COMPILATION_FAILED"})
        assert send(client, event("TRANSFER", next_seq)).json()["decision"] == expected
        replay = send(client, payload)
        assert (replay.status_code, replay.content) == (422, failure.content)
        state = client.app.state.processor.sessions["S-1"]
        assert set(state.history) == set(range(1, next_seq + 1))
        assert state.expected_seq == next_seq + 1
