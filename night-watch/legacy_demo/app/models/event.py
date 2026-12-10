"""Validate incoming fraud events."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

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
    # Official events contain type-specific fields.  Task 2 only consumes the
    # common envelope and account/time fields, so retain the remaining fields
    # for dotted event-fact resolution without taking ownership of every event
    # handler in this model.
    model_config = ConfigDict(strict=True, frozen=True, extra="allow")

    event_id: Identifier | None = None
    session_id: Identifier
    seq: Annotated[int, Field(ge=0)] | None = None
    event_type: str = Field(validation_alias=AliasChoices("event_type", "type"))
    account_id: Identifier
    occurred_at: datetime = Field(
        default=DEFAULT_OCCURRED_AT,
        validation_alias=AliasChoices("occurred_at", "timestamp", "event_time", "ts"),
    )
    amount_minor: Annotated[int, Field(gt=0)] | None = None
    amount: Annotated[int, Field(gt=0)] | None = None
    currency: Literal["BDT"] | None = None
    received_at: datetime | None = None
    customer: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_unknown_legacy_transaction_fields(cls, value: object) -> object:
        """Keep the original prototype contract strict while accepting official fields."""
        if isinstance(value, dict) and value.get("event_type") == "transaction":
            allowed = {
                "event_id",
                "session_id",
                "seq",
                "event_type",
                "account_id",
                "occurred_at",
                "timestamp",
                "event_time",
                "ts",
                "amount_minor",
                "currency",
                "received_at",
            }
            if set(value) - allowed:
                raise ValueError("Legacy transactions do not accept unknown fields")
        return value

    @field_validator("occurred_at", "received_at", mode="before")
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

    @property
    def history_key(self) -> str:
        """Return the legacy id or the official (session, seq) identity."""
        if self.event_id is not None:
            return self.event_id
        if self.seq is None:
            raise ValueError("Official events require seq when event_id is absent")
        return f"{self.session_id}:{self.seq}"

    def model_dump(self, *args: object, **kwargs: object) -> dict[str, Any]:
        """Keep the original transaction serialization stable for idempotency callers."""
        if self.event_type == "transaction":
            kwargs.setdefault("exclude_none", True)
            kwargs.setdefault("exclude_defaults", True)
        return super().model_dump(*args, **kwargs)  # type: ignore[arg-type]
