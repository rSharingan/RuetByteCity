"""Test priority, overlap, stopping, and disabled-rule behavior."""

from legacy_demo.app.main import DEMO_RULES
from legacy_demo.app.services.rule_compiler import compile_rules
from legacy_demo.app.services.rule_engine import EvaluationResult, evaluate_rules
from legacy_demo.app.services.rule_parser import parse_rules

VELOCITY_FACT = "f.out_count_10m"
AMOUNT_FACT = "f.amount_minor"
DISABLED_FACT = "f.out_count_30m"


class TrackingFacts(dict[str, int]):
    """Record fact access so tests observe actual evaluator execution."""

    def __init__(self, values: dict[str, int]) -> None:
        super().__init__(values)
        self.accessed: list[str] = []

    def get(self, key: str, default: int | None = None) -> int | None:
        self.accessed.append(key)
        return super().get(key, default)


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


def velocity(
    priority: int, *, rule_id: str = "velocity", stop: bool = False
) -> dict[str, object]:
    return rule(
        rule_id,
        priority,
        fact=VELOCITY_FACT,
        value=3,
        decision="hold",
        reason="ACCOUNT_TAKEOVER",
        stop=stop,
    )


def amount(
    priority: int, *, rule_id: str = "amount", stop: bool = False
) -> dict[str, object]:
    return rule(
        rule_id,
        priority,
        fact=AMOUNT_FACT,
        value=5_000_000,
        decision="block",
        reason="AMOUNT_THRESHOLD",
        stop=stop,
    )


def run(
    definitions: tuple[dict[str, object], ...],
    *,
    out_count: int = 3,
    amount_minor: int = 5_000_000,
) -> tuple[tuple[str, ...], tuple[str, ...], EvaluationResult]:
    disabled = rule(
        "disabled-sentinel",
        1,
        fact=DISABLED_FACT,
        value=1,
        decision="block",
        reason="DISABLED_REASON",
        stop=True,
        enabled=False,
    )
    compiled = compile_rules(parse_rules((disabled, *definitions)))
    facts = TrackingFacts(
        {
            VELOCITY_FACT: out_count,
            AMOUNT_FACT: amount_minor,
            DISABLED_FACT: 99,
        }
    )
    result = evaluate_rules(facts, compiled)

    assert compiled[0].id == "disabled-sentinel"
    assert DISABLED_FACT not in facts.accessed
    assert "disabled-sentinel" not in result.matched_rule_ids
    assert "DISABLED_REASON" not in result.reasons
    return (
        tuple(item.id for item in compiled),
        tuple(facts.accessed),
        result,
    )


def test_a_velocity_has_higher_execution_priority() -> None:
    compiled, evaluated, result = run((amount(20), velocity(10)))
    assert compiled == ("disabled-sentinel", "velocity", "amount")
    assert evaluated == (VELOCITY_FACT, AMOUNT_FACT)
    assert result.matched_rule_ids == ("velocity", "amount")
    assert result.decision == "hold"
    assert result.reasons == ("ACCOUNT_TAKEOVER", "AMOUNT_THRESHOLD")


def test_b_amount_has_higher_execution_priority() -> None:
    compiled, evaluated, result = run((velocity(20), amount(10)))
    assert compiled == ("disabled-sentinel", "amount", "velocity")
    assert evaluated == (AMOUNT_FACT, VELOCITY_FACT)
    assert result.matched_rule_ids == ("amount", "velocity")
    assert result.decision == "block"
    assert result.reasons == ("AMOUNT_THRESHOLD", "ACCOUNT_TAKEOVER")


def test_c_equal_priority_uses_code_point_rule_id_order() -> None:
    compiled, evaluated, result = run(
        (
            velocity(10, rule_id="a-velocity"),
            amount(10, rule_id="A-amount"),
        )
    )
    assert compiled == ("disabled-sentinel", "A-amount", "a-velocity")
    assert evaluated == (AMOUNT_FACT, VELOCITY_FACT)
    assert result.matched_rule_ids == ("A-amount", "a-velocity")
    assert result.decision == "block"
    assert result.reasons == ("AMOUNT_THRESHOLD", "ACCOUNT_TAKEOVER")


def test_d_sample_velocity_and_amount_rules_both_match() -> None:
    compiled, evaluated, result = run((DEMO_RULES[0], DEMO_RULES[1]))
    assert compiled == (
        "disabled-sentinel",
        "rapid-outgoing-transactions",
        "block-large-amount",
    )
    assert evaluated == (VELOCITY_FACT, AMOUNT_FACT)
    assert result.matched_rule_ids == (
        "rapid-outgoing-transactions",
        "block-large-amount",
    )
    assert result.decision == "hold"
    assert result.reasons == ("ACCOUNT_TAKEOVER", "AMOUNT_THRESHOLD")


def test_e_only_amount_rule_matches() -> None:
    _, evaluated, result = run((velocity(10), amount(20)), out_count=2)
    assert evaluated == (VELOCITY_FACT, AMOUNT_FACT)
    assert result.matched_rule_ids == ("amount",)
    assert result.decision == "block"
    assert result.reasons == ("AMOUNT_THRESHOLD",)


def test_f_only_velocity_rule_matches() -> None:
    _, evaluated, result = run(
        (velocity(10), amount(20)), amount_minor=4_999_999
    )
    assert evaluated == (VELOCITY_FACT, AMOUNT_FACT)
    assert result.matched_rule_ids == ("velocity",)
    assert result.decision == "hold"
    assert result.reasons == ("ACCOUNT_TAKEOVER",)


def test_g_first_matching_rule_with_stop_true_stops_evaluation() -> None:
    _, evaluated, result = run((amount(10, stop=True), velocity(20)))
    assert evaluated == (AMOUNT_FACT,)
    assert result.matched_rule_ids == ("amount",)
    assert result.decision == "block"
    assert result.reasons == ("AMOUNT_THRESHOLD",)


def test_h_first_matching_rule_with_stop_false_continues_evaluation() -> None:
    _, evaluated, result = run((velocity(10, stop=False), amount(20)))
    assert evaluated == (VELOCITY_FACT, AMOUNT_FACT)
    assert result.matched_rule_ids == ("velocity", "amount")
    assert result.decision == "hold"
    assert result.reasons == ("ACCOUNT_TAKEOVER", "AMOUNT_THRESHOLD")
