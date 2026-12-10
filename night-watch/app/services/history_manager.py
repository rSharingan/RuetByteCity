"""Canonical request identity and immutable response records."""

import json
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256

from app.models.event import OfficialEvent
from app.models.response import HttpReply


def canonical_json(value: object) -> str:
    if isinstance(value, dict):
        fields = (
            f"{json.dumps(key)}:{canonical_json(value[key])}"
            for key in sorted(value)
        )
        return "{" + ",".join(fields) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(canonical_json, value)) + "]"
    if isinstance(value, Decimal):
        # Keep fractional JSON values exact without conflating them with integers.
        sign, digits, exponent = value.as_tuple()
        coefficient = "".join(map(str, digits))
        trimmed = coefficient.rstrip("0")
        exponent = exponent + len(coefficient) - len(trimmed) if trimmed else 0
        return f"{'-' if sign else ''}{trimmed or '0'}e{exponent}"
    return json.dumps(value, allow_nan=False)


@dataclass(frozen=True)
class RequestIdentity:
    canonical_payload: bytes
    fingerprint: str

    @classmethod
    def from_payload(cls, payload: dict) -> "RequestIdentity":
        canonical = canonical_json(payload).encode("ascii")
        return cls(canonical, sha256(canonical).hexdigest())


@dataclass(frozen=True)
class ProcessedEvent:
    event: OfficialEvent
    identity: RequestIdentity
    reply: HttpReply
