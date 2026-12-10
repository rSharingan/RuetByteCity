"""Evaluate generic rules in compiler order."""

from dataclasses import dataclass
from typing import Mapping
import unicodedata

from legacy_demo.app.models.response import Decision
from legacy_demo.app.services.rule_parser import (
    AllCondition,
    AnyCondition,
    Condition,
    FactCondition,
    NotCondition,
    Rule,
)

MISSING = object()


@dataclass(frozen=True)
class RuleMatch:
    rule_id: str
    decision: Decision
    reason: str
    freeze: bool
    stop: bool


@dataclass(frozen=True)
class EvaluationResult:
    decision: Decision
    matches: tuple[RuleMatch, ...] = ()

    @property
    def matched_rule_ids(self) -> tuple[str, ...]:
        return tuple(match.rule_id for match in self.matches)

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(match.reason for match in self.matches)

    @property
    def reason_codes(self) -> tuple[str, ...]:
        """Response builders consume reason codes in evaluation order."""
        return self.reasons


def _strict_equal(left: object, right: object) -> bool:
    """JSON equality is type-strict; in particular booleans are not numbers."""
    if type(left) is not type(right):
        return False
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            _strict_equal(left_item, right_item)
            for left_item, right_item in zip(left, right, strict=True)
        )
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            _strict_equal(left[key], right[key]) for key in left
        )
    return left == right


def _evaluate_leaf(condition: FactCondition, facts: Mapping[str, object]) -> bool:
    fact_value = facts.get(condition.fact, MISSING)
    if condition.op == "is_missing":
        return fact_value is MISSING or fact_value is None
    if fact_value is MISSING or fact_value is None:
        return False

    value = condition.value
    if condition.op == "eq":
        return _strict_equal(fact_value, value)
    if condition.op == "neq":
        return type(fact_value) is type(value) and not _strict_equal(fact_value, value)
    if condition.op in {"gt", "gte", "lt", "lte"}:
        if type(fact_value) is not int or type(value) is not int:
            return False
        return {
            "gt": fact_value > value,
            "gte": fact_value >= value,
            "lt": fact_value < value,
            "lte": fact_value <= value,
        }[condition.op]
    if condition.op in {"in", "not_in"}:
        if not isinstance(value, list):
            return False
        found = any(_strict_equal(fact_value, item) for item in value)
        return found if condition.op == "in" else not found
    if condition.op == "contains_any":
        if not isinstance(fact_value, str) or not isinstance(value, list):
            return False
        normalized = unicodedata.normalize("NFC", fact_value).lower()
        return any(
            unicodedata.normalize("NFC", item).lower() in normalized
            for item in value
            if isinstance(item, str)
        )
    return False


def evaluate_condition(condition: Condition, facts: Mapping[str, object]) -> bool:
    """Evaluate an official condition without raising on missing or mismatched facts."""
    if isinstance(condition, FactCondition):
        return _evaluate_leaf(condition, facts)
    if isinstance(condition, AllCondition):
        return all(evaluate_condition(child, facts) for child in condition.children)
    if isinstance(condition, AnyCondition):
        return any(evaluate_condition(child, facts) for child in condition.children)
    if isinstance(condition, NotCondition):
        return not evaluate_condition(condition.child, facts)
    return False


def evaluate_rules(
    facts: Mapping[str, object],
    rules: tuple[Rule, ...],
    default_decision: Decision = "allow",
) -> EvaluationResult:
    """Preserve first-match decisions while recording later non-stopped matches."""
    matches: list[RuleMatch] = []
    for rule in rules:
        if not rule.enabled:
            continue
        if evaluate_condition(rule.condition, facts):
            matches.append(
                RuleMatch(
                    rule_id=rule.id,
                    decision=rule.decision,
                    reason=rule.reason,
                    freeze=rule.freeze,
                    stop=rule.stop,
                )
            )
            if rule.stop:
                break

    decision: Decision = matches[0].decision if matches else default_decision
    return EvaluationResult(decision=decision, matches=tuple(matches))


def evaluate(amount: int, rules: tuple[Rule, ...]) -> Decision:
    """Compatibility wrapper for the original amount-only public function."""
    return evaluate_rules({"f.amount_minor": amount}, rules).decision
