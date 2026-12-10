"""Validate session lifecycle requests and hold per-session rule state."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from legacy_demo.app.models.response import Decision
from legacy_demo.app.services.rule_parser import Rule


def _parse_timestamp(value: object) -> object:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Timestamp must be ISO-8601") from exc
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


Timestamp = Annotated[datetime, BeforeValidator(_parse_timestamp)]
SequenceNumber = Annotated[int, Field(ge=0)]


class RulesetDefault(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    decision: Literal["APPROVE", "HOLD", "DECLINE"]
    reason: str


class EnglishRule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    priority: Annotated[int, Field(gt=0)]
    enabled: bool
    text: str


class RulesetDefinition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str
    default: RulesetDefault
    rules: tuple[EnglishRule, ...]


class AccountConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: str
    customer_id: str
    balance: int


class NightConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    night_start: str
    night_end: str
    hold_capacity_per_hour: Annotated[int, Field(ge=0)]
    gap_timeout_ms: Annotated[int, Field(ge=0)]
    accounts: tuple[AccountConfig, ...]
    rules: RulesetDefinition


class SessionStart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    seq: SequenceNumber
    type: Literal["SESSION_START"]
    ts: Timestamp
    received_at: Timestamp
    config: NightConfig


class RulesUpdate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    seq: SequenceNumber
    type: Literal["RULES_UPDATE"]
    ts: Timestamp
    received_at: Timestamp
    rules: RulesetDefinition


class SessionState(BaseModel):
    model_config = ConfigDict(frozen=True)

    session_id: str
    account_id: str | None = None
    event_ids: tuple[str, ...] = ()
    config: NightConfig | None = None
    accounts: tuple[AccountConfig, ...] = ()
    active_ruleset_version: str | None = None
    active_rules: tuple[Rule, ...] = ()
    default_decision: Decision = "allow"
    default_reason: str = "NONE"
    next_seq: int | None = None
