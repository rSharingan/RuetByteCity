"""Test priority, stopping, disabled rules, and overlapping decisions."""

from app.services.rule_compiler import compile_rules
from app.services.rule_engine import EvaluationResult, evaluate_rules
from app.services.rule_parser import parse_rules


def rule(
    rule_id: str,
    priority: int,
    *,
    fact: str,
    value: int,
    decision: str,
    reason: str,
    stop: bool,
    enabled: bool = True,
) -> dict[str, object]:
    return {
        "id": rule_id,
        "priority": priority,
        "enabled": enabled,
        "fact": fact,
        "operator": "gte",
        "value": value,
        "decision": decision,
        "reason": reason,
        "freeze": False,
        "stop": stop,
    }


def run(*definitions: dict[str, object]) -> EvaluationResult:
    rules = compile_rules(parse_rules(tuple(definitions)))
    return evaluate_rules(
        {"f.out_count_10m": 3, "f.amount_minor": 5_000_000}, rules
    )


def test_velocity_executes_before_amount() -> None:
    result = run(
        rule("amount", 20, fact="f.amount_minor", value=1, decision="block", reason="AMOUNT", stop=True),
        rule("velocity", 10, fact="f.out_count_10m", value=3, decision="hold", reason="ACCOUNT_TAKEOVER", stop=False),
    )
    assert result.matched_rule_ids == ("velocity", "amount")
    assert result.decision == "hold"
    assert result.reasons == ("ACCOUNT_TAKEOVER", "AMOUNT")


def test_amount_executes_before_velocity_and_stop_true_stops() -> None:
    result = run(
        rule("velocity", 20, fact="f.out_count_10m", value=3, decision="hold", reason="VELOCITY", stop=False),
        rule("amount", 10, fact="f.amount_minor", value=1, decision="block", reason="AMOUNT", stop=True),
    )
    assert result.matched_rule_ids == ("amount",)
    assert result.decision == "block"


def test_equal_priority_uses_rule_id_order() -> None:
    result = run(
        rule("z-velocity", 10, fact="f.out_count_10m", value=3, decision="hold", reason="VELOCITY", stop=False),
        rule("a-amount", 10, fact="f.amount_minor", value=1, decision="block", reason="AMOUNT", stop=False),
    )
    assert result.matched_rule_ids == ("a-amount", "z-velocity")
    assert result.decision == "block"


def test_disabled_rules_are_ignored() -> None:
    result = run(
        rule("disabled", 1, fact="f.amount_minor", value=1, decision="block", reason="DISABLED", stop=True, enabled=False),
        rule("velocity", 2, fact="f.out_count_10m", value=3, decision="hold", reason="VELOCITY", stop=False),
    )
    assert result.matched_rule_ids == ("velocity",)
    assert result.decision == "hold"


def test_stop_false_continues_after_a_match() -> None:
    result = run(
        rule("first", 1, fact="f.out_count_10m", value=3, decision="hold", reason="FIRST", stop=False),
        rule("second", 2, fact="f.amount_minor", value=1, decision="block", reason="SECOND", stop=False),
    )
    assert result.matched_rule_ids == ("first", "second")
    assert result.decision == "hold"

