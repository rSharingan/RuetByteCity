"""Test rule validation, precedence, and amount boundaries."""

import pytest
from pydantic import ValidationError

from legacy_demo.app.main import DEMO_RULES
from legacy_demo.app.services.rule_compiler import compile_rules
from legacy_demo.app.services.rule_engine import evaluate
from legacy_demo.app.services.rule_parser import parse_rules


@pytest.mark.parametrize(
    ("amount", "decision"),
    [(999_999, "allow"), (1_000_000, "hold"), (4_999_999, "hold"), (5_000_000, "block")],
)
def test_decision_boundaries(amount: int, decision: str) -> None:
    rules = compile_rules(parse_rules(DEMO_RULES[::-1]))
    assert evaluate(amount, rules) == decision


def test_invalid_rule_definitions_are_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_rules(({"priority": 1, "minimum_amount": -1, "decision": "hold"},))
    with pytest.raises(ValueError, match="IDs must be unique"):
        compile_rules(parse_rules((DEMO_RULES[0], DEMO_RULES[0])))


@pytest.mark.parametrize(
    "overrides",
    [
        {"priority": True},
        {"priority": 0},
        {"minimum_amount": "1000000"},
        {"minimum_amount": 1000000.0},
        {"decision": "freeze"},
        {"unexpected_field": 1},
    ],
)
def test_rule_definitions_require_strict_fields(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        parse_rules(({**DEMO_RULES[0], **overrides},))


def test_first_matching_priority_wins_even_with_overlapping_thresholds() -> None:
    definitions = (
        {"priority": 20, "minimum_amount": 10, "decision": "block"},
        {"priority": 5, "minimum_amount": 20, "decision": "hold"},
    )
    rules = compile_rules(parse_rules(definitions))
    assert [evaluate(amount, rules) for amount in (9, 10, 20)] == ["allow", "block", "hold"]
    assert evaluate(20, compile_rules(parse_rules(()))) == "allow"
