"""Validate incoming transaction events."""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def require_nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("Identifier must not be blank")
    return value


Identifier = Annotated[str, AfterValidator(require_nonblank)]


class Event(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    event_id: Identifier
    session_id: Identifier
    event_type: Literal["transaction"]
    account_id: Identifier
    amount_minor: Annotated[int, Field(gt=0)]
    currency: Literal["BDT"]
