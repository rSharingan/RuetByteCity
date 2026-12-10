"""Validate incoming fraud events."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

DEFAULT_OCCURRED_AT = datetime(1970, 1, 1, tzinfo=UTC)


def require_nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("Identifier must not be blank")
    return value


Identifier = Annotated[str, AfterValidator(require_nonblank)]


class Event(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    event_id: Identifier
    session_id: Identifier
    event_type: str
    account_id: Identifier
    occurred_at: datetime = Field(
        default=DEFAULT_OCCURRED_AT,
        validation_alias=AliasChoices("occurred_at", "timestamp", "event_time"),
    )
    amount_minor: Annotated[int, Field(gt=0)] | None = None
    currency: Literal["BDT"] | None = None

    @field_validator("occurred_at", mode="before")
    @classmethod
    def parse_occurred_at(cls, value: object) -> object:
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("occurred_at must be an ISO-8601 timestamp") from exc
        return value

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, value: str) -> str:
        if value == "transaction" or (
            value and all(character.isupper() or character == "_" for character in value)
        ):
            return value
        raise ValueError("Event type must be 'transaction' or an uppercase identifier")

    @model_validator(mode="after")
    def validate_legacy_transaction(self) -> "Event":
        """Keep the original transaction request contract strict."""
        if self.event_type == "transaction" and (
            self.amount_minor is None or self.currency is None
        ):
            raise ValueError("Legacy transactions require amount_minor and currency")
        if self.occurred_at.tzinfo is None:
            object.__setattr__(self, "occurred_at", self.occurred_at.replace(tzinfo=UTC))
        return self
