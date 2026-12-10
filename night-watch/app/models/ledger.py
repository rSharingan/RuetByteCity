"""Whole-Taka balances and hold records for one simulated night."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from app.models.event import AccountConfig

HoldStatus = Literal["OPEN", "RELEASED", "CAPTURED"]


@dataclass(frozen=True)
class AccountState:
    account_id: str
    customer_id: str
    opening_balance: int
    posted_balance: int
    reserved_balance: int = 0
    frozen: bool = False

    @property
    def available_balance(self) -> int:
        return self.posted_balance - self.reserved_balance


@dataclass(frozen=True)
class Hold:
    session_id: str
    original_seq: int
    sender_account_id: str
    receiver_account_id: str | None
    amount: int
    event_type: str
    rail: str | None
    created_at: str
    status: HoldStatus = "OPEN"
    resolved_at: str | None = None
    resolution_seq: int | None = None


@dataclass(frozen=True)
class LedgerState:
    accounts: Mapping[str, AccountState]
    holds: Mapping[int, Hold] = field(default_factory=lambda: MappingProxyType({}))
    hourly_holds: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    confirmed_fraud_payees: frozenset[str] = frozenset()
    external_credits: int = 0
    finalized_external_debits: int = 0

    @classmethod
    def open(cls, accounts: list[AccountConfig]) -> "LedgerState":
        return cls(MappingProxyType({
            item.account_id: AccountState(item.account_id, item.customer_id, item.balance, item.balance)
            for item in accounts
        }))

    def verify(self) -> None:
        reserved = Counter()
        issued = Counter()
        for hold in self.holds.values():
            issued[dhaka_hour(hold.created_at)] += 1
            if hold.status == "OPEN":
                reserved[hold.sender_account_id] += hold.amount
        if dict(issued) != self.hourly_holds:
            raise ValueError("Hourly HOLD capacity does not reconcile")

        posted = opening = 0
        for account in self.accounts.values():
            if account.reserved_balance != reserved[account.account_id]:
                raise ValueError("Account reservation does not match its open holds")
            if account.reserved_balance < 0 or account.available_balance < 0:
                raise ValueError("Account has a negative reserved or available balance")
            posted += account.posted_balance
            opening += account.opening_balance

        if posted != opening + self.external_credits - self.finalized_external_debits:
            raise ValueError("Posted balances do not reconcile with external flows")


def dhaka_hour(timestamp: str) -> str:
    # Event timestamps are validated as whole-second Bangladesh time (+06:00).
    return timestamp[:13]
