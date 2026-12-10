"""Read and validate application-owned amount rule definitions."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

PositiveInteger = Annotated[int, Field(gt=0)]


class AmountRule(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    priority: PositiveInteger
    minimum_amount: PositiveInteger
    decision: Literal["hold", "block"]


def parse_rules(definitions: tuple[dict[str, object], ...]) -> tuple[AmountRule, ...]:
    return tuple(AmountRule.model_validate(definition) for definition in definitions)
