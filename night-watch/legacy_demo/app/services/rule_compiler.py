"""Prepare parsed rules in evaluation order."""

from legacy_demo.app.services.rule_parser import Rule


def compile_rules(rules: tuple[Rule, ...]) -> tuple[Rule, ...]:
    if len({rule.id for rule in rules}) != len(rules):
        raise ValueError("Rule IDs must be unique")
    return tuple(sorted(rules, key=lambda rule: (rule.priority, rule.id)))
