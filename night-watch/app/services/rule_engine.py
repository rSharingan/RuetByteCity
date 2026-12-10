"""Evaluate generic rules in compiler order."""

from dataclasses import dataclass
from typing import Mapping

from app.models.response import Decision
from app.services.rule_parser import Rule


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


def evaluate_rules(facts: Mapping[str, int], rules: tuple[Rule, ...]) -> EvaluationResult:
    """Preserve first-match decisions while recording later non-stopped matches."""
    matches: list[RuleMatch] = []
    for rule in rules:
        if not rule.enabled:
            continue
        fact_value = facts.get(rule.fact)
        if fact_value is not None and rule.operator == "gte" and fact_value >= rule.value:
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

    decision: Decision = matches[0].decision if matches else "allow"
    return EvaluationResult(decision=decision, matches=tuple(matches))


def evaluate(amount: int, rules: tuple[Rule, ...]) -> Decision:
    """Compatibility wrapper for the original amount-only public function."""
    return evaluate_rules({"f.amount_minor": amount}, rules).decision
