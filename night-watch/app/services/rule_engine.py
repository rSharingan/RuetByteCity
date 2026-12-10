"""Evaluate amount rules in priority order."""

from app.models.response import Decision
from app.services.rule_parser import AmountRule


def evaluate(amount: int, rules: tuple[AmountRule, ...]) -> Decision:
    for rule in rules:
        if amount >= rule.minimum_amount:
            return rule.decision
    return "allow"
