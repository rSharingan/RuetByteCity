"""Run the upstream velocity scenarios through the official banking API."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.rule_compiler import HybridRuleCompiler
from tests import ACK, event, ruleset, send, start


@pytest.mark.parametrize("text", [
    "If the account has already made 3 or more outgoing payments "
    "(a transfer, MFS cash-out, card payment or bill payment) in the "
    "10 minutes before this one, then hold it for the analysts as an "
    "account takeover, and keep checking the rest.",
    "Hold it for the analysts as an account takeover when this account "
    "already made at least 3 outgoing payments (a transfer, MFS cash-out, "
    "card payment or bill payment) in the 10 minutes before this event, "
    "and keep checking the rest.",
])
def test_velocity_after_update_reserves_once_and_captures_internal_transfer(text):
    updated = ruleset()
    updated["version"] = "R-2"
    updated["rules"] = [
        {"id": "velocity", "priority": 10, "enabled": True, "text": text},
    ]
    with TestClient(create_app(compiler=HybridRuleCompiler())) as client:
        assert send(client, start()).json() == ACK
        for seq, kind in enumerate(("CARD_TXN", "MFS_CASHOUT", "BILL_PAY"), 2):
            assert send(client, event(kind, seq)).json()["decision"] == "APPROVE"
        assert send(client, event("RULES_UPDATE", 5, rules=updated)).json() == ACK
        transfer = event("TRANSFER", 6)
        held = send(client, transfer)
        assert held.status_code == 200
        body = held.json()
        assert body["matched_rules"] == ["velocity"]
        assert body["decision"] == "HOLD"
        assert body["reason_codes"] == ["ACCOUNT_TAKEOVER"]
        assert body["facts"]["f.out_count_10m"] == 3
        assert body["balance_after"] == 520
        assert send(client, transfer).content == held.content
        state = client.app.state.processor.sessions["S-1"]
        assert state.accounts["A-2"].posted_balance == 200
        verdict = event("ANALYST_VERDICT", 7, ref_seq=6, verdict="LEGIT")
        assert send(client, verdict).json() == ACK
        assert send(client, verdict).json() == ACK
        assert state.accounts["A-1"].posted_balance == 520
        assert state.accounts["A-2"].posted_balance == 320
        state.ledger.verify()
