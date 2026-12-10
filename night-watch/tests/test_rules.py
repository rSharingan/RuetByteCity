"""Test rule validation, precedence, and amount boundaries."""

import pytest
from pydantic import ValidationError

from app.main import DEMO_RULES
from app.services.rule_compiler import compile_rules
from app.services.rule_engine import evaluate
from app.services.rule_parser import parse_rules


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
    with pytest.raises(ValueError, match="priorities must be unique"):
        compile_rules(parse_rules((DEMO_RULES[0], DEMO_RULES[0])))
