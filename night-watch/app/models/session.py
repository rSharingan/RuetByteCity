"""In-memory state for an independent simulated night."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.models.event import NightConfig, OfficialEvent
from app.models.ledger import AccountState, LedgerState
from app.models.response import HttpReply
from app.services.history_manager import ProcessedEvent, RequestIdentity
from app.services.rule_engine import CompiledRules


@dataclass(frozen=True)
class PendingEvent:
    event: OfficialEvent
    identity: RequestIdentity
    arrived_at: float
    deadline: float
    result: asyncio.Future[HttpReply]


@dataclass
class SessionState:
    session_id: str
    config: NightConfig
    customer_accounts: dict[str, str]
    ledger: LedgerState
    rules: CompiledRules
    expected_seq: int = 1
    ended: bool = False
    history: dict[int, ProcessedEvent] = field(default_factory=dict)
    pending: dict[int, PendingEvent] = field(default_factory=dict)
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)
    worker: asyncio.Task[None] | None = None

    @property
    def accounts(self) -> Mapping[str, AccountState]:
        return self.ledger.accounts

    @property
    def balances(self) -> dict[str, int]:
        return {key: account.available_balance for key, account in self.accounts.items()}
