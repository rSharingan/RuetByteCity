"""Interface for deterministic evaluation of a compiled ruleset."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import JsonValue

from app.models.event import MoneyEvent, Transfer
from app.models.response import BankDecision, RuleReason
from app.services.feature_engine import BUILTINS, FEATURES, FactReader
from app.services.history_manager import ProcessedEvent
from app.services.rule_ast import RuleBody
from app.services.rule_parser import DefaultOutcome


@dataclass(frozen=True)
class RuleEvaluation:
    decision: BankDecision
    reason_codes: tuple[RuleReason, ...]
    matched_rules: tuple[str, ...] = ()
    # True when at least one matched DECLINE rule requests a freeze.
    freeze_requested: bool = False
    facts: dict[str, JsonValue] = field(default_factory=dict)
    explanation: str | None = None


@dataclass(frozen=True)
class RuleContext:
    available_balance: int
    history: Mapping[int, ProcessedEvent]
    confirmed_fraud_payees: frozenset[str]

    def banking_fact(self, event: MoneyEvent, name: str) -> int | bool | None:
        if name == "account.balance":
            return self.available_balance
        if name == "counterparty.confirmed_fraud" and isinstance(event, Transfer):
            return event.counterparty.account_id in self.confirmed_fraud_payees
        return None


class CompiledRules(Protocol):
    def evaluate(self, event: MoneyEvent, context: RuleContext) -> RuleEvaluation: ...


@dataclass(frozen=True)
class DefaultRules:
    outcome: DefaultOutcome

    def evaluate(self, event: MoneyEvent, context: RuleContext) -> RuleEvaluation:
        return RuleEvaluation(self.outcome.decision, (self.outcome.reason,))


def aggregate_matches(matches: list[tuple[str, RuleBody]]) -> RuleEvaluation:
    """Provisional: first match sets decision; reasons remain in evaluation order."""
    return RuleEvaluation(
        matches[0][1].decision,
        tuple(body.reason for _, body in matches),
        tuple(rule_id for rule_id, _ in matches),
        any(body.decision == "DECLINE" and body.freeze for _, body in matches),
    )


@dataclass(frozen=True)
class EvaluatedRuleset:
    outcome: DefaultOutcome
    rules: tuple[tuple[str, RuleBody], ...]
    required_facts: tuple[str, ...]

    @classmethod
    def build(cls, outcome, rules):
        keywords = set().union(*(rule.when.keywords for _, rule in rules))
        required = tuple(sorted(keywords & (BUILTINS.keys() | FEATURES.keys())))
        return cls(outcome, rules, required)

    def evaluate(self, event: MoneyEvent, context: RuleContext) -> RuleEvaluation:
        reader = FactReader(event, context)
        matches = []
        for rule_id, rule in self.rules:
            if rule.when.matches(reader.read):
                matches.append((rule_id, rule))
                if rule.stop:
                    break
        result = aggregate_matches(matches) if matches else DefaultRules(self.outcome).evaluate(event, context)
        facts = {name: reader.read(name) for name in self.required_facts}
        explanation = f"{result.decision} by " + (", ".join(result.matched_rules) or "the ruleset default")
        return RuleEvaluation(
            result.decision, result.reason_codes, result.matched_rules, result.freeze_requested,
            facts, f"{explanation} ({', '.join(result.reason_codes)}).",
        )
