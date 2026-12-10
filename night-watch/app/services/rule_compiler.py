"""Prepare parsed rules in evaluation order."""

from app.services.rule_parser import AmountRule


def compile_rules(rules: tuple[AmountRule, ...]) -> tuple[AmountRule, ...]:
    if len({rule.priority for rule in rules}) != len(rules):
        raise ValueError("Rule priorities must be unique")
    return tuple(sorted(rules, key=lambda rule: rule.priority))
