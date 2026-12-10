"""Read and validate the supported subset of the Night Watch Rule Language."""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

PositiveInteger = Annotated[int, Field(gt=0)]
NonNegativeInteger = Annotated[int, Field(ge=0)]
SupportedFact = Literal[
    "f.amount_minor",
    "f.out_count_10m",
    "f.out_count_15m",
    "f.out_count_20m",
    "f.out_count_25m",
    "f.out_count_30m",
]


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("Rule identifiers and reasons must not be blank")
    return value


NonBlankString = Annotated[str, AfterValidator(_nonblank)]


class Rule(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    id: NonBlankString
    priority: PositiveInteger
    enabled: bool = True
    fact: SupportedFact
    operator: Literal["gte"]
    value: NonNegativeInteger
    decision: Literal["hold", "block"]
    reason: NonBlankString
    freeze: bool = False
    stop: bool = True

    @field_validator("decision", mode="before")
    @classmethod
    def normalize_decision(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value


# Kept as an import-compatible name for callers of the amount-only prototype.
AmountRule = Rule


def _normalize_definition(
    definition: dict[str, object], index: int
) -> dict[str, object]:
    if "minimum_amount" in definition:
        return {
            "id": definition.get("id", f"amount-{index + 1}"),
            "priority": definition["priority"],
            "enabled": definition.get("enabled", True),
            "fact": "f.amount_minor",
            "operator": "gte",
            "value": definition["minimum_amount"],
            "decision": definition["decision"],
            "reason": definition.get("reason", "AMOUNT_THRESHOLD"),
            "freeze": definition.get("freeze", False),
            "stop": definition.get("stop", True),
        }

    normalized = dict(definition)
    condition = normalized.pop("when", None)
    action = normalized.pop("then", None)
    if isinstance(condition, dict):
        normalized.update(condition)
    if isinstance(action, dict):
        normalized.update(action)
    if "op" in normalized and "operator" not in normalized:
        normalized["operator"] = normalized.pop("op")
    if "rule_id" in normalized and "id" not in normalized:
        normalized["id"] = normalized.pop("rule_id")
    return normalized


def parse_rules(definitions: tuple[dict[str, object], ...]) -> tuple[Rule, ...]:
    return tuple(
        Rule.model_validate(_normalize_definition(definition, index))
        for index, definition in enumerate(definitions)
    )
