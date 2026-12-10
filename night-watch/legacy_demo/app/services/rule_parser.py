"""Compile Task 2 rules and model the official recursive condition language."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated, Literal, Protocol, TypeAlias

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, field_validator

Operator = Literal[
    "eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"
]
OPERATORS = frozenset(
    {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}
)


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("Rule identifiers and reasons must not be blank")
    return value


NonBlankString = Annotated[str, AfterValidator(_nonblank)]
NonNegativeInteger = Annotated[int, Field(strict=True, ge=0)]
PositiveInteger = Annotated[int, Field(strict=True, gt=0)]


@dataclass(frozen=True)
class FactCondition:
    fact: str
    op: Operator
    value: object = None


@dataclass(frozen=True)
class AllCondition:
    children: tuple[Condition, ...]


@dataclass(frozen=True)
class AnyCondition:
    children: tuple[Condition, ...]


@dataclass(frozen=True)
class NotCondition:
    child: Condition


Condition: TypeAlias = FactCondition | AllCondition | AnyCondition | NotCondition


class Rule(BaseModel):
    model_config = ConfigDict(
        strict=True, frozen=True, extra="forbid", arbitrary_types_allowed=True
    )

    id: NonBlankString
    priority: PositiveInteger
    enabled: bool = True
    condition: Condition
    decision: Literal["allow", "hold", "block"]
    reason: NonBlankString
    freeze: bool = False
    stop: bool = True

    @field_validator("decision", mode="before")
    @classmethod
    def normalize_decision(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return {
            "APPROVE": "allow",
            "HOLD": "hold",
            "DECLINE": "block",
        }.get(value, value.lower())


AmountRule = Rule


class EnglishRuleLike(Protocol):
    id: str
    priority: int
    enabled: bool
    text: str


class RuleCompilationError(ValueError):
    """English text cannot be compiled without guessing its meaning."""


def parse_condition(definition: object, *, depth: int = 1) -> Condition:
    """Parse the official recursive condition structure with strict value types."""
    if depth > 5:
        raise ValueError("Conditions may contain at most 5 levels of nesting")
    if not isinstance(definition, dict):
        raise ValueError("A condition must be a JSON object")

    if "fact" in definition:
        fact = definition.get("fact")
        op = definition.get("op", definition.get("operator"))
        if not isinstance(fact, str) or not fact:
            raise ValueError("A fact comparison requires a fact name")
        if not isinstance(op, str) or op not in OPERATORS:
            raise ValueError("Unsupported rule operator")
        value = definition.get("value")
        if op in {"gt", "gte", "lt", "lte"} and type(value) is not int:
            raise ValueError(f"{op} requires an integer value")
        if op in {"in", "not_in"} and not isinstance(value, list):
            raise ValueError(f"{op} requires an array value")
        if op == "contains_any" and (
            not isinstance(value, list)
            or not all(isinstance(item, str) for item in value)
        ):
            raise ValueError("contains_any requires an array of strings")
        return FactCondition(fact=fact, op=op, value=value)  # type: ignore[arg-type]

    group_keys = [key for key in ("all", "any", "not") if key in definition]
    if len(group_keys) != 1:
        raise ValueError("A condition must contain exactly one official condition form")
    key = group_keys[0]
    child_data = definition[key]
    if key == "not":
        return NotCondition(parse_condition(child_data, depth=depth + 1))
    if not isinstance(child_data, (list, tuple)):
        raise ValueError(f"{key} requires an array of conditions")
    children = tuple(parse_condition(item, depth=depth + 1) for item in child_data)
    return AllCondition(children) if key == "all" else AnyCondition(children)


def _decision_from_text(text: str) -> str:
    if re.search(r"\bapprove\b", text):
        return "allow"
    if re.search(r"\bhold\b", text):
        return "hold"
    if re.search(r"\b(decline|block)\b", text):
        return "block"
    raise RuleCompilationError("Rule outcome must be APPROVE, HOLD or DECLINE")


def _reason_from_text(text: str, *, legacy_amount_rule: bool = False) -> str:
    phrases = {
        "account takeover": "ACCOUNT_TAKEOVER",
        "mule activity": "MULE_ACTIVITY",
        "social engineering scam": "SOCIAL_ENGINEERING_SCAM",
        "card testing": "CARD_TESTING",
        "dormant reactivation": "DORMANT_REACTIVATION",
        "no fraud reason": "NONE",
    }
    for phrase, reason in phrases.items():
        if phrase in text:
            return reason
    if legacy_amount_rule and ("large amount" in text or "large transaction" in text):
        return "AMOUNT_THRESHOLD"
    raise RuleCompilationError("Rule reason is not supported")


def _threshold(text: str) -> int | None:
    match = re.search(r"(?:at\s+least\s+(\d+)|(\d+)\s+or\s+more)", text)
    return None if match is None else int(match.group(1) or match.group(2))


def _stop_from_text(text: str) -> bool:
    if "keep checking the rest" in text or "keep checking" in text:
        return False
    if "don't check any further rules" in text or "do not check any further rules" in text:
        return True
    return True  # compatibility with the pre-spec amount fixture


def parse_english_rule(definition: EnglishRuleLike) -> Rule:
    """Compile official Task 2 velocity wording and the legacy amount fixture."""
    text = " ".join(definition.text.lower().replace("’", "'").split())
    decision = _decision_from_text(text)
    stop = _stop_from_text(text)
    freeze = "freeze the account" in text or (
        "freeze" in text and "do not freeze" not in text
    )

    outgoing_names = (
        "transfer" in text
        and "mfs cash-out" in text
        and "card payment" in text
        and "bill payment" in text
    )
    if "outgoing payment" in text and outgoing_names:
        threshold = _threshold(text)
        window_match = re.search(
            r"(?:in|during)\s+(?:the\s+)?(\d+)\s+minutes?\s+before", text
        )
        if threshold is None or window_match is None:
            raise RuleCompilationError("Outgoing rule threshold or window is invalid")
        window = int(window_match.group(1))
        if window not in {10, 15, 20, 25, 30}:
            raise RuleCompilationError("Outgoing rule window is not defined")
        condition = FactCondition(f"f.out_count_{window}m", "gte", threshold)
        reason = _reason_from_text(text)
    elif "amount" in text or "large transaction" in text:
        legacy_match = re.search(r"bdt\s*([0-9][0-9,]*)\s+or\s+more", text)
        official_match = re.search(
            r"amount\s+(?:is\s+)?(?:at\s+least\s+(\d+)|(\d+)\s+taka\s+or\s+more)",
            text,
        )
        if legacy_match is not None:
            condition = FactCondition(
                "f.amount_minor",
                "gte",
                int(legacy_match.group(1).replace(",", "")) * 100,
            )
            legacy_amount = True
        elif official_match is not None:
            condition = FactCondition(
                "event.amount",
                "gte",
                int(official_match.group(1) or official_match.group(2)),
            )
            legacy_amount = False
        else:
            raise RuleCompilationError("Amount rule threshold is invalid")
        reason = _reason_from_text(text, legacy_amount_rule=legacy_amount)
    else:
        raise RuleCompilationError("Rule condition is not supported")

    if freeze and decision != "block":
        raise RuleCompilationError("Only DECLINE rules may freeze an account")
    try:
        return Rule.model_validate(
            {
                "id": definition.id,
                "priority": definition.priority,
                "enabled": definition.enabled,
                "condition": condition,
                "decision": decision,
                "reason": reason,
                "freeze": freeze,
                "stop": stop,
            }
        )
    except (TypeError, ValueError) as exc:
        raise RuleCompilationError("Rule could not be compiled") from exc


def parse_english_rules(rules: tuple[EnglishRuleLike, ...]) -> tuple[Rule, ...]:
    return tuple(parse_english_rule(rule) for rule in rules)


def _parse_rule_definition(definition: dict[str, object], index: int) -> Rule:
    data = dict(definition)
    if "minimum_amount" in data:
        allowed = {
            "id", "priority", "enabled", "minimum_amount", "decision",
            "reason", "freeze", "stop",
        }
        minimum = TypeAdapter(NonNegativeInteger).validate_python(data["minimum_amount"])
        condition = FactCondition("f.amount_minor", "gte", minimum)
        rule_id = data.get("id", f"amount-{index + 1}")
        decision = data["decision"]
        reason = data.get("reason", "AMOUNT_THRESHOLD")
        freeze = data.get("freeze", False)
        stop = data.get("stop", True)
    else:
        allowed = (
            {"id", "rule_id", "priority", "enabled", "when", "then"}
            if "when" in data
            else {
                "id", "rule_id", "priority", "enabled", "fact", "operator",
                "op", "value", "decision", "reason", "freeze", "stop",
            }
        )
        raw_condition = data.get("when")
        if raw_condition is None:
            raw_condition = {
                "fact": data.get("fact"),
                "op": data.get("operator", data.get("op")),
                "value": data.get("value"),
            }
        condition = parse_condition(raw_condition)
        action = data.get("then")
        action_data = action if isinstance(action, dict) else data
        rule_id = data.get("id", data.get("rule_id"))
        decision = action_data.get("decision")
        reason = action_data.get("reason")
        freeze = action_data.get("freeze", data.get("freeze", False))
        stop = action_data.get("stop", data.get("stop", True))

    rule_data = {
        "id": rule_id,
        "priority": data.get("priority"),
        "enabled": data.get("enabled", True),
        "condition": condition,
        "decision": decision,
        "reason": reason,
        "freeze": freeze,
        "stop": stop,
    }
    rule_data.update({key: data[key] for key in set(data) - allowed})
    return Rule.model_validate(rule_data)


def parse_rules(definitions: tuple[dict[str, object], ...]) -> tuple[Rule, ...]:
    """Parse structured rules used by the generic Task 2 interface."""
    return tuple(
        _parse_rule_definition(definition, index)
        for index, definition in enumerate(definitions)
    )
