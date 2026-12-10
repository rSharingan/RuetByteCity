"""Models for the rule desk's English ruleset envelope."""

from pydantic import BaseModel, ConfigDict

from app.models.response import BankDecision, RuleReason


class RulesInput(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="ignore")


class DefaultOutcome(RulesInput):
    decision: BankDecision
    reason: RuleReason


class EnglishRule(RulesInput):
    id: str
    priority: int
    enabled: bool
    text: str


class EnglishRuleset(RulesInput):
    version: str
    default: DefaultOutcome
    rules: list[EnglishRule]
