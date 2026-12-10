"""Check strict AST semantics, natural-language compilation and official facts."""

import asyncio
import json
from datetime import datetime, timedelta

import pytest

from app.models.event import parse_event
from app.models.response import ACK
from app.services.feature_engine import BUILTINS, FEATURES, FactReader
from app.services.history_manager import ProcessedEvent, RequestIdentity
from app.services.rule_ast import parse_body, parse_condition
from app.services.rule_compiler import CompilationFailed, HybridRuleCompiler, validate_batch
from app.services.rule_engine import RuleContext
from app.services.rule_parser import EnglishRuleset
from app.services.rule_text import compile_text
from tests import event, ruleset


@pytest.mark.parametrize(("op", "fact", "literal", "expected"), [
    ("eq", True, 1, False),
    ("neq", False, 0, False),
    ("eq", "1", 1, False),
    ("eq", None, None, False),
    ("neq", None, "x", False),
    ("is_missing", None, 7, True),
    ("is_missing", "", None, False),
    ("gt", 2**40, 2**40 - 1, True),
    ("gte", -5, -5, True),
    ("lt", -5, -4, True),
    ("lte", True, 1, False),
    ("in", 5, [], False),
    ("in", False, [0, 1], False),
    ("not_in", 5, [], True),
    ("not_in", None, [], False),
    ("contains_any", "CAFE\u0301 বাংলাদেশ", ["café", "অন্য"], True),
    ("contains_any", "x", [""], True),
    ("contains_any", "", [], False),
])
def test_leaf_operators(op, fact, literal, expected):
    condition = parse_condition({"fact": "event.amount", "op": op, "value": literal})
    assert condition.matches(lambda _: fact) is expected


def test_empty_groups_and_missing_under_not():
    node = {"all": [
        {"all": []}, {"not": {"any": []}},
        {"not": {"fact": "f.undefined", "op": "eq", "value": 4}},
    ]}
    assert parse_condition(node).matches(lambda _: None)


@pytest.mark.parametrize("node", [
    {"op": "eq", "fact": "f.x", "value": 1.0},
    {"op": "contains_any", "fact": "f.x", "value": [1]},
    {"all": [], "any": []},
    {"fact": "f.x", "op": "unsupported", "value": 1},
    {"not": {"not": {"not": {"not": {"not": {"all": []}}}}}},
])
def test_invalid_ast(node):
    with pytest.raises(ValueError):
        parse_condition(node)


def test_literals_and_outcomes_are_checked_in_provider_output():
    source = ('If the memo equals "বাংলা", then hold it as mule activity and keep checking the rest.',)
    body = {"when": {"fact": "event.memo", "op": "eq", "value": "বাংলা"},
            "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY"}, "stop": False}
    assert validate_batch(json.dumps({"rules": [body]}), source)[0].decision == "HOLD"
    body["when"]["value"] = "different"
    with pytest.raises(ValueError, match="Quoted literals"):
        validate_batch(json.dumps({"rules": [body]}), source)
    body["then"]["freeze"] = True
    with pytest.raises(ValueError, match="Invalid rule outcome"):
        parse_body(body)
    with pytest.raises(ValueError, match="Repeated JSON"):
        validate_batch('{"rules": [], "rules": []}', ())


def test_local_paraphrases_and_outcome_first():
    direct = "If the amount is at least 15000 Taka, then hold it as mule activity and keep checking the rest."
    reversed_order = "Hold it for the analysts as mule activity when the amount is 15000 Taka or more. Once that matches, keep checking the rest."
    assert compile_text(direct) == compile_text(reversed_order)


def test_local_spoken_any_and_exact_quoted_list():
    spoken = ('If any one of these: the amount is at least 100 Taka, the memo equals "x", '
              "then hold it as mule activity and keep checking the rest.")
    body = compile_text(spoken)
    assert body.when.kind == "any"
    assert body.when.matches({"event.amount": 1, "event.memo": "x"}.get)
    listed = ('If the memo contains any of these, ignoring case: "বাংলা", "café", '
              "then hold it as mule activity and keep checking the rest.")
    assert compile_text(listed).when.matches(lambda _: "CAFE\u0301")


def test_nested_paraphrase_preserves_the_missing_check_inside_either():
    text = (
        "Decline it as card testing and freeze the account provided that both the amount is "
        'more than 100 Taka and either the memo is missing or null or the memo equals "  Pay, অথবা  ". '
        "Once that matches, don’t check any further rules."
    )
    body = compile_text(text)
    assert (body.decision, body.freeze, body.stop) == ("DECLINE", True, True)
    for memo, amount, expected in (
        (None, 101, True), ("  Pay, অথবা  ", 101, True), ("Pay, অথবা", 101, False),
        ("", 101, False), (None, 100, False),
    ):
        assert body.when.matches({"event.memo": memo, "event.amount": amount}.get) is expected


def test_quoted_desk_values_preserve_literal_backslashes_in_parser_and_validator():
    literal = r"বিল\new\temp"
    text = f'Hold it as mule activity when the memo equals "{literal}". Once that matches, keep checking the rest.'
    local = compile_text(text)
    assert local.when.value == literal
    assert not local.when.matches(lambda _: "বিল\new\temp")
    remote = {
        "when": {"fact": "event.memo", "op": "eq", "value": literal},
        "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY"},
        "stop": False,
    }
    assert validate_batch(json.dumps({"rules": [remote]}), (text,))[0] == local


def test_unseen_provider_rule_keeps_undefined_fact_and_strict_type_mismatch():
    text = (
        "If either the payment risk score is missing or null or whether the payee is new "
        "is not equal to the number 1, then hold it as mule activity and keep checking the rest."
    )
    remote = {
        "when": {"any": [
            {"fact": "f.payment_risk_score", "op": "is_missing"},
            {"fact": "counterparty.is_new", "op": "neq", "value": 1},
        ]},
        "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY"},
        "stop": False,
    }
    body, = validate_batch(json.dumps({"rules": [remote]}), (text,))
    assert body.when.matches(reader().read)
    assert not body.when.matches({"f.payment_risk_score": 40, "counterparty.is_new": True}.get)


def test_outcome_first_preserves_quoted_control_words_and_conjunctions():
    phrase = "freeze the account, and don't check any further rules"
    text = (
        f'Hold it as mule activity when the memo equals "{phrase}" and the amount is at least 100 Taka. '
        "Once that matches, keep checking the rest."
    )
    body = compile_text(text)
    assert not body.freeze and not body.stop
    assert body.when.matches({"event.memo": phrase, "event.amount": 100}.get)
    assert not body.when.matches({"event.memo": phrase, "event.amount": 99}.get)


def test_provider_accepts_spoken_age_band_and_rejects_invented_numeric_check():
    source = ("If the customer is aged 60 or more, then hold it as mule activity and keep checking the rest.",)
    node = {
        "when": {"fact": "event.customer.age_band", "op": "eq", "value": "60+"},
        "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY"},
        "stop": False,
    }
    assert validate_batch(json.dumps({"rules": [node]}), source)[0].when.value == "60+"
    node["when"] = {"all": [node["when"], {"fact": "event.amount", "op": "gt", "value": 500}]}
    with pytest.raises(ValueError, match="Numeric literals"):
        validate_batch(json.dumps({"rules": [node]}), source)


def test_batch_cache_reuses_bodies_but_preserves_metadata_and_provisional_aggregation():
    class Provider:
        calls = 0

        async def complete(self, messages, validate, deadline):
            self.calls += 1
            source = json.loads(messages[1]["content"])["rules"]
            outputs = {
                "an opaque rule": {
                    "when": {"all": []}, "then": {"decision": "APPROVE", "reason": "NONE"}, "stop": True,
                },
                "second opaque rule references 0": {
                    "when": {"fact": "account.balance", "op": "gte", "value": 0},
                    "then": {"decision": "DECLINE", "reason": "CARD_TESTING", "freeze": True}, "stop": False,
                },
            }
            return validate(json.dumps({"rules": [outputs[text] for text in source]}))

    async def scenario():
        provider = Provider()
        compiler = HybridRuleCompiler(provider)
        config = ruleset()
        config["rules"] = [
            {"id": "z", "priority": 1, "enabled": True, "text": "second opaque rule references 0"},
            {"id": "a", "priority": 1, "enabled": True, "text": "an opaque rule"},
            {"id": "disabled", "priority": 0, "enabled": False, "text": "disabled"},
        ]
        deadline = asyncio.get_running_loop().time() + 1
        transfer = parse_event(event("TRANSFER"))
        context = RuleContext(999, {}, frozenset())
        first = await compiler.compile_async(EnglishRuleset.model_validate(config), deadline)
        result = first.evaluate(transfer, context)
        assert (result.decision, result.matched_rules, result.facts) == ("APPROVE", ("a",), {"account.balance": 999})
        config["rules"][0]["priority"] = 0
        config["rules"][1]["id"] = "new-id"
        second = (await compiler.compile_async(EnglishRuleset.model_validate(config), deadline)).evaluate(transfer, context)
        assert (second.decision, second.matched_rules, second.freeze_requested) == ("DECLINE", ("z", "new-id"), True)
        assert second.reason_codes == ("CARD_TESTING", "NONE")
        assert provider.calls == 1
    asyncio.run(scenario())


def test_provider_result_after_cutoff_is_not_cached():
    class LateProvider:
        async def complete(self, messages, validate, deadline):
            await asyncio.sleep(max(0.0, deadline - asyncio.get_running_loop().time()) + 0.01)
            body = {
                "when": {"all": []},
                "then": {"decision": "HOLD", "reason": "NONE"},
                "stop": True,
            }
            return validate(json.dumps({"rules": [body]}))

    async def scenario():
        compiler = HybridRuleCompiler(LateProvider())
        config = EnglishRuleset.model_validate(ruleset(enabled=True))
        deadline = asyncio.get_running_loop().time() + 0.02
        with pytest.raises(CompilationFailed, match="deadline exceeded"):
            await compiler.compile_async(config, deadline)
        assert not compiler.cache and not compiler.in_flight

    asyncio.run(scenario())


NOW = datetime.fromisoformat("2026-12-11T00:15:00+06:00")


def timed(kind, seq, minutes=0, **fields):
    ts = (NOW - timedelta(minutes=minutes)).isoformat()
    return event(kind, seq, ts=ts, received_at=NOW.isoformat(), **fields)


def reader(kind="TRANSFER", earlier=(), **fields):
    history = {
        row["seq"]: ProcessedEvent(parse_event(row), RequestIdentity.from_payload(row), ACK)
        for row in earlier
    }
    return FactReader(parse_event(timed(kind, 40, **fields)), RuleContext(65000, history, frozenset({"A-2"})))


@pytest.mark.parametrize(("name", "current", "past", "expected"), [
    ("f.agents_90m", "MFS_CASHOUT", timed("MFS_CASHOUT", 2, 90, agent_id="OTHER"), 2),
    ("f.bills_20m", "BILL_PAY", timed("BILL_PAY", 2, 20), 1),
    ("f.card_30m", "CARD_TXN", timed("CARD_TXN", 2, 30), 1),
    ("f.card_cnt_5m", "CARD_TXN", timed("CARD_TXN", 2, 5), 1),
    ("f.card_count_10m", "CARD_TXN", timed("CARD_TXN", 2, 10), 1),
    ("f.card_max_120m", "CARD_TXN", timed("CARD_TXN", 2, 120, amount=99), 120),
    ("f.card_max_30m", "CARD_TXN", timed("CARD_TXN", 2, 30, amount=99), 99),
    ("f.card_txn_15m", "CARD_TXN", timed("CARD_TXN", 2, 15), 1),
    ("f.cash_count_60m", "MFS_CASHOUT", timed("MFS_CASHOUT", 2, 60), 1),
    ("f.cash_max_45m", "TRANSFER", timed("MFS_CASHOUT", 2, 45, amount=80), 80),
    ("f.cashouts_10m", "TRANSFER", timed("MFS_CASHOUT", 2, 10), 1),
    ("f.cp_senders_30m", "TRANSFER", timed("TRANSFER", 2, 30, account_id="A-9"), 2),
    ("f.cust_amt_60m", "TRANSFER", timed("TRANSFER", 2, 60, amount=55), 55),
    ("f.dev_big_60m", "TRANSFER", timed("TRANSFER", 2, 60, amount=10000), 1),
    ("f.dev_fail_30m", "TRANSFER", timed("LOGIN", 2, 30, success=False), 1),
    ("f.dev_people_60m", "TRANSFER", timed("LOGIN", 2, 60), 1),
    ("f.devices_60m", "TRANSFER", timed("LOGIN", 2, 60), 1),
    ("f.failed_25m", "TRANSFER", timed("LOGIN", 2, 25, success=False), 1),
    ("f.last_memo", "TRANSFER", timed("TRANSFER", 2, 100, memo="old"), "old"),
    ("f.last_out_memo", "TRANSFER", timed("MFS_CASHOUT", 2, 100, memo="earlier"), "earlier"),
    ("f.last_reset_method", "TRANSFER", timed("PASSWORD_RESET", 2, 50), "SMS_OTP"),
    ("f.mins_since_device_change", "TRANSFER", timed("DEVICE_CHANGE", 2, 8), 8),
    ("f.mins_since_fail", "TRANSFER", timed("LOGIN", 2, 9, success=False), 9),
    ("f.mins_since_login", "TRANSFER", timed("LOGIN", 2, 7), 7),
    ("f.mins_since_out", "TRANSFER", timed("BILL_PAY", 2, 6), 6),
    ("f.mins_since_reset", "TRANSFER", timed("PASSWORD_RESET", 2, 5), 5),
    ("f.mins_since_sim_swap", "TRANSFER", timed("SIM_SWAP", 2, 15), 15),
    ("f.new_device", "TRANSFER", timed("DEVICE_CHANGE", 2, 10), "D-2"),
    ("f.out_cnt_60m", "TRANSFER", timed("CARD_TXN", 2, 60), 1),
    ("f.out_new_sum_90m", "TRANSFER", timed("TRANSFER", 2, 90, amount=77), 77),
    ("f.out_sum_30m_inc", "TRANSFER", timed("CARD_TXN", 2, 30, amount=20), 140),
    ("f.payers_60m", "TRANSFER", timed("TRANSFER", 2, 60, account_id="A-9"), 1),
    ("f.senders_15m", "TRANSFER", timed("TRANSFER", 2, 15, account_id="A-9"), 2),
    ("f.senders_to_cp_60m", "TRANSFER", timed("TRANSFER", 2, 60, account_id="A-9"), 2),
    ("f.small_card_10m", "CARD_TXN", timed("CARD_TXN", 2, 10, amount=100), 1),
    ("f.tr_max_60m", "TRANSFER", timed("TRANSFER", 2, 60, amount=80), 80),
    *[(f"f.failed_logins_{n}m", "TRANSFER", timed("LOGIN", 2, n, success=False), 1) for n in (20, 30, 45, 60)],
    *[(f"f.out_count_{n}m", "TRANSFER", timed("BILL_PAY", 2, n), 1) for n in (10, 15, 20, 25, 30)],
    *[(f"f.out_sum_{n}m", "TRANSFER", timed("BILL_PAY", 2, n, amount=75), 75) for n in (15, 30, 60, 90)],
])
def test_all_historical_keywords(name, current, past, expected):
    assert reader(current, [past]).read(name) == expected


def test_missing_empty_cutoff_and_builtin_fields():
    past = [timed("TRANSFER", 2, 11), timed("BENEFICIARY_ADD", 3, 5)]
    facts = reader(earlier=past)
    assert facts.read("f.out_count_10m") == 0
    assert facts.read("f.card_count_10m") is None
    assert facts.read("f.mins_since_fail") is None
    assert facts.read("f.undefined") is None
    assert facts.read("event.received_at") is None
    assert facts.read("event.rail") == "INTERNAL"
    assert facts.read("counterparty.first_seen_days") is None
    assert {name: facts.read(name) for name in BUILTINS} == {
        "account.balance": 65000, "txn.hour": 0, "txn.geo_is_home": True,
        "txn.amount_pct_of_monthly_avg": 4, "counterparty.is_new": True,
        "counterparty.first_seen_days": None, "counterparty.confirmed_fraud": True,
        "counterparty.mins_since_beneficiary_add": 5,
    }
    assert len(FEATURES) == 49
