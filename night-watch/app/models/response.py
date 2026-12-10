"""Official decision and error responses."""

from dataclasses import dataclass
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

BankDecision = Literal["APPROVE", "HOLD", "DECLINE"]
Decision = Literal["APPROVE", "HOLD", "DECLINE", "ACK"]
RuleReason = Literal[
    "NONE", "ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING", "DORMANT_REACTIVATION",
]
Reason = RuleReason | Literal["ACCOUNT_FROZEN", "INSUFFICIENT_FUNDS", "HOLD_CAPACITY_EXCEEDED"]
ErrorCode = Literal[
    "MALFORMED_JSON", "MISSING_FIELD", "INVALID_FIELD", "UNKNOWN_TYPE", "UNKNOWN_SESSION",
    "UNKNOWN_ACCOUNT", "PAYLOAD_MISMATCH", "STALE_SEQ", "COMPILATION_FAILED",
]


class ApiError(ValueError):
    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code)
        self.code = code


class FreezeAction(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["FREEZE"] = "FREEZE"
    account_id: str


class DecisionResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    decision: Decision
    reason_codes: tuple[Reason, ...] = ("NONE",)
    matched_rules: tuple[str, ...] = ()
    actions: tuple[FreezeAction, ...] = ()
    balance_after: int | None = None
    facts: dict[str, JsonValue] | None = None
    explanation: str | None = None


@dataclass(frozen=True)
class HttpReply:
    status: int
    body: bytes

    @classmethod
    def decision(cls, response: DecisionResponse) -> "HttpReply":
        return cls(200, response.model_dump_json(exclude_none=True).encode("utf-8"))

    @classmethod
    def error(cls, code: ErrorCode) -> "HttpReply":
        if code == "COMPILATION_FAILED":
            status = 422
        elif code in ("PAYLOAD_MISMATCH", "STALE_SEQ"):
            status = 409
        else:
            status = 400
        return cls(status, json.dumps({"error": code}, separators=(",", ":")).encode("utf-8"))


ACK = HttpReply.decision(DecisionResponse(decision="ACK"))
