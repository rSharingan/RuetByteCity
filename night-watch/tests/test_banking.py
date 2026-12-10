"""Mandatory banking vectors and lifecycle regressions through POST /decide."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models.response import HttpReply
from app.services.rule_engine import RuleEvaluation
from tests import ACK, CUSTOMER, event, ruleset, send, start


class TestRules:
    __test__ = False

    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.contexts = []

    def evaluate(self, event, context):
        self.contexts.append((event.seq, context.available_balance, tuple(context.history)))
        decision, freeze = self.outcomes.get(event.seq, ("APPROVE", False))
        facts = {"account.balance": context.banking_fact(event, "account.balance")}
        if event.type == "TRANSFER":
            facts["counterparty.confirmed_fraud"] = context.banking_fact(
                event, "counterparty.confirmed_fraud"
            )
        return RuleEvaluation(decision, ("NONE",), ("test-rule",), freeze, facts)


class Compiler:
    def __init__(self, outcomes):
        self.active = TestRules(outcomes)

    def compile(self, rules):
        return self.active


def open_night(client, *, opening=100000, receiver=10000, capacity=5, session="S-1", gap=100):
    payload = start(session, opening=opening, gap=gap)
    payload["config"]["accounts"][1]["balance"] = receiver
    payload["config"]["hold_capacity_per_hour"] = capacity
    assert send(client, payload).json() == ACK
    return client.app.state.processor.sessions[session]


def outgoing(seq, amount, *, internal=False, **fields):
    return event("TRANSFER", seq, amount=amount, rail="INTERNAL" if internal else "NPSB", **fields)


def verdict(client, seq, ref_seq, decision="FRAUD"):
    return send(client, event("ANALYST_VERDICT", seq, ref_seq=ref_seq, verdict=decision))


def assert_balance(state, posted, reserved, available, account_id="A-1"):
    account = state.accounts[account_id]
    assert (account.posted_balance, account.reserved_balance, account.available_balance) == (
        posted, reserved, available,
    )
    state.ledger.verify()


def test_vectors_a_b_basic_and_multiple_holds():
    with TestClient(create_app(compiler=Compiler({2: ("HOLD", False), 3: ("HOLD", False)}))) as client:
        state = open_night(client)
        first = send(client, outgoing(2, 25000)).json()
        assert (first["decision"], first["balance_after"]) == ("HOLD", 75000)
        assert_balance(state, 100000, 25000, 75000)
        assert send(client, outgoing(3, 15000)).json()["balance_after"] == 60000
        assert_balance(state, 100000, 40000, 60000)
        assert dict(state.ledger.hourly_holds) == {"2026-12-10T22": 2}


def test_vector_c_fraud_after_credit_and_original_response_replay():
    with TestClient(create_app(compiler=Compiler({2: ("HOLD", False)}))) as client:
        state = open_night(client)
        payload = outgoing(2, 25000, internal=True)
        original = send(client, payload)
        assert original.json()["balance_after"] == 75000
        assert send(client, event("SALARY_CREDIT", 3, amount=10000)).json()["balance_after"] == 85000
        released = verdict(client, 4, 2)
        assert released.json() == ACK
        assert verdict(client, 4, 2).content == released.content
        assert verdict(client, 5, 2).json() == ACK
        assert verdict(client, 6, 2, "LEGIT").json() == ACK
        assert send(client, payload).content == original.content
        assert_balance(state, 110000, 0, 110000)
        assert_balance(state, 10000, 0, 10000, "A-2")
        assert state.ledger.holds[2].status == "RELEASED"
        assert state.ledger.holds[2].resolution_seq == 4
        assert state.ledger.external_credits == 10000


def test_vector_d_capture_after_intervening_debit():
    with TestClient(create_app(compiler=Compiler({2: ("HOLD", False)}))) as client:
        state = open_night(client)
        send(client, outgoing(2, 25000))
        approved = send(client, outgoing(3, 10000)).json()
        assert approved["balance_after"] == 65000
        assert approved["facts"]["account.balance"] == 75000
        captured = verdict(client, 4, 2, "LEGIT")
        assert captured.json() == ACK
        assert verdict(client, 4, 2, "LEGIT").content == captured.content
        assert verdict(client, 5, 2, "LEGIT").json() == ACK
        assert verdict(client, 6, 2).json() == ACK
        assert_balance(state, 65000, 0, 65000)
        assert state.ledger.finalized_external_debits == 35000
        assert state.ledger.holds[2].status == "CAPTURED"
        assert state.ledger.holds[2].resolution_seq == 4


def test_vector_e_internal_hold_settles_each_leg_once():
    with TestClient(create_app(compiler=Compiler({2: ("HOLD", False)}))) as client:
        state = open_night(client, opening=80000)
        reply = send(client, outgoing(2, 15000, internal=True)).json()
        assert (reply["decision"], reply["balance_after"]) == ("HOLD", 65000)
        assert_balance(state, 80000, 15000, 65000)
        assert_balance(state, 10000, 0, 10000, "A-2")
        assert verdict(client, 3, 2, "LEGIT").json() == ACK
        assert_balance(state, 65000, 0, 65000)
        assert_balance(state, 25000, 0, 25000, "A-2")
        assert sum(account.posted_balance for account in state.accounts.values()) == 90000


def test_vector_f_capacity_exhaustion_and_no_slot_restoration():
    outcomes = {seq: ("HOLD", False) for seq in (2, 3, 4, 6)}
    with TestClient(create_app(compiler=Compiler(outcomes))) as client:
        state = open_night(client, capacity=2)
        assert send(client, outgoing(2, 10000)).json()["decision"] == "HOLD"
        assert send(client, outgoing(3, 20000)).json()["decision"] == "HOLD"
        response = send(client, outgoing(4, 5000, internal=True)).json()
        assert (response["decision"], response["reason_codes"]) == ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"])
        assert response["matched_rules"] == ["test-rule"]
        assert response["facts"]["account.balance"] == 70000
        assert_balance(state, 95000, 30000, 65000)
        assert_balance(state, 15000, 0, 15000, "A-2")
        assert verdict(client, 5, 2).json() == ACK
        assert_balance(state, 95000, 20000, 75000)
        assert send(client, outgoing(6, 5000)).json()["decision"] == "APPROVE"
        assert dict(state.ledger.hourly_holds) == {"2026-12-10T22": 2}
        assert tuple(state.ledger.holds) == (2, 3)


def test_vector_h_freeze_precedes_funds_and_allows_salary():
    compiler = Compiler({2: ("DECLINE", True)})
    with TestClient(create_app(compiler=compiler)) as client:
        state = open_night(client, opening=50000)
        freeze = send(client, outgoing(2, 10000)).json()
        assert freeze["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
        assert freeze["balance_after"] == 50000
        blocked = send(client, outgoing(3, 60000)).json()
        assert blocked["reason_codes"] == ["ACCOUNT_FROZEN"]
        assert blocked["balance_after"] == 50000
        assert blocked["matched_rules"] == blocked["actions"] == []
        assert "facts" not in blocked
        salary = send(client, event("SALARY_CREDIT", 4, amount=20000)).json()
        assert (salary["decision"], salary["reason_codes"], salary["balance_after"]) == (
            "APPROVE", ["NONE"], 70000,
        )
        assert state.accounts["A-1"].frozen
        assert compiler.active.contexts == [(2, 50000, (1,))]
        second = open_night(client, session="S-2")
        assert not second.accounts["A-1"].frozen


def test_vector_j_large_integers_and_exact_funds():
    with TestClient(create_app(compiler=Compiler({2: ("HOLD", False)}))) as client:
        state = open_night(client, opening=10_000_000_000)
        assert send(client, outgoing(2, 3_000_000_000)).json()["balance_after"] == 7_000_000_000
        assert send(client, outgoing(3, 7_000_000_000)).json()["decision"] == "APPROVE"
        assert_balance(state, 3_000_000_000, 3_000_000_000, 0)


@pytest.mark.parametrize("original_decision", ["APPROVE", "HOLD", "DECLINE"])
def test_fraud_payee_is_exposed_for_every_original_transfer_decision(original_decision):
    with TestClient(create_app(compiler=Compiler({2: (original_decision, False)}))) as client:
        state = open_night(client)
        initial = send(client, outgoing(2, 1000)).json()
        assert initial["facts"]["counterparty.confirmed_fraud"] is False
        assert verdict(client, 3, 2).json() == ACK
        response = send(client, outgoing(4, 500)).json()
        assert response["decision"] == "APPROVE"
        assert response["facts"]["counterparty.confirmed_fraud"] is True
        assert not state.accounts["A-1"].frozen
        other = open_night(client, session="S-2")
        assert not other.ledger.confirmed_fraud_payees


def test_verdicts_for_absent_skipped_future_and_non_money_events_are_noops():
    with TestClient(create_app()) as client:
        state = open_night(client, gap=0)
        ledger = state.ledger
        assert verdict(client, 3, 2).json() == ACK
        assert verdict(client, 4, 1).json() == ACK
        assert verdict(client, 5, 9).json() == ACK
        assert verdict(client, 6, 6).json() == ACK
        assert state.ledger is ledger


def test_frozen_receiver_gets_internal_approval_and_held_capture():
    outcomes = {2: ("HOLD", True), 3: ("DECLINE", True), 5: ("APPROVE", True)}
    with TestClient(create_app(compiler=Compiler(outcomes))) as client:
        state = open_night(client)
        held = send(client, outgoing(2, 1000, internal=True)).json()
        assert not held["actions"]
        freeze_receiver = event("BILL_PAY", 3, account_id="A-2", customer=dict(CUSTOMER, id="C-2"))
        assert send(client, freeze_receiver).json()["actions"][0]["account_id"] == "A-2"
        assert verdict(client, 4, 2, "LEGIT").json() == ACK
        assert send(client, outgoing(5, 2000, internal=True)).json()["actions"] == []
        assert_balance(state, 13000, 0, 13000, "A-2")
        assert state.accounts["A-2"].frozen
        assert not state.accounts["A-1"].frozen


def test_capacity_uses_event_hour_and_holds_remain_open_after_midnight_and_end():
    outcomes = {seq: ("HOLD", False) for seq in (2, 3, 4, 5)}
    with TestClient(create_app(compiler=Compiler(outcomes))) as client:
        state = open_night(client, capacity=1)
        for seq, ts, decision in (
            (2, "2026-12-10T22:59:58+06:00", "HOLD"),
            (3, "2026-12-10T22:59:59+06:00", "APPROVE"),
            (4, "2026-12-10T23:00:00+06:00", "HOLD"),
            (5, "2026-12-11T00:00:00+06:00", "HOLD"),
        ):
            request = outgoing(seq, 1000, ts=ts, received_at="2026-12-11T00:01:00+06:00")
            assert send(client, request).json()["decision"] == decision

        assert send(client, event(
            "SESSION_END", 6, ts="2026-12-11T04:00:00+06:00", received_at="2026-12-11T04:00:00+06:00",
        )).json() == ACK
        assert {seq: hold.status for seq, hold in state.ledger.holds.items()} == {
            2: "OPEN", 4: "OPEN", 5: "OPEN",
        }
        assert dict(state.ledger.hourly_holds) == {
            "2026-12-10T22": 1, "2026-12-10T23": 1, "2026-12-11T00": 1,
        }
        assert_balance(state, 99000, 3000, 96000)


def test_zero_capacity_and_retry_after_rule_update():
    with TestClient(create_app()) as client:
        opening = start(rules=ruleset("HOLD"))
        opening["config"]["hold_capacity_per_hour"] = 0
        assert send(client, opening).json() == ACK
        payload = outgoing(2, 500, internal=True)
        original = send(client, payload)
        assert original.json()["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        assert send(client, event("RULES_UPDATE", 3, rules=ruleset("DECLINE"))).json() == ACK
        assert send(client, payload).content == original.content
        state = client.app.state.processor.sessions["S-1"]
        assert not state.ledger.hourly_holds and not state.ledger.holds
        assert_balance(state, 500, 0, 500)
        assert_balance(state, 700, 0, 700, "A-2")


def test_failure_after_planning_internal_credit_leaves_both_accounts_and_cache_unchanged(monkeypatch):
    with TestClient(create_app()) as client:
        state = open_night(client)
        ledger = state.ledger
        payload = outgoing(2, 1000, internal=True)

        def fail(response):
            raise RuntimeError("Injected failure serializing a prepared response")

        with monkeypatch.context() as patch:
            patch.setattr(HttpReply, "decision", fail)
            assert send(client, payload).status_code == 500
        assert state.ledger is ledger
        assert state.expected_seq == 2
        assert tuple(state.history) == (1,)
        assert send(client, payload).status_code == 200
        assert_balance(state, 99000, 0, 99000)
        assert_balance(state, 11000, 0, 11000, "A-2")


def test_failed_candidate_verification_keeps_hold_open_until_retry(monkeypatch):
    from app.models.ledger import LedgerState

    with TestClient(create_app(compiler=Compiler({2: ("HOLD", False)}))) as client:
        state = open_night(client)
        send(client, outgoing(2, 1000, internal=True))
        ledger = state.ledger

        def fail(candidate):
            assert candidate.holds[2].status == "CAPTURED"
            assert candidate.accounts["A-2"].posted_balance == 11000
            raise ValueError("Injected reconciliation failure")

        with monkeypatch.context() as patch:
            patch.setattr(LedgerState, "verify", fail)
            assert verdict(client, 3, 2, "LEGIT").status_code == 500
        assert state.ledger is ledger
        assert state.ledger.holds[2].status == "OPEN"
        assert tuple(state.history) == (1, 2)
        assert verdict(client, 3, 2, "LEGIT").json() == ACK
        assert_balance(state, 99000, 0, 99000)
        assert_balance(state, 11000, 0, 11000, "A-2")
