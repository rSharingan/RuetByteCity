"""Coordinate per-night processing, response replay and live ruleset activation."""

import asyncio
import logging
from dataclasses import dataclass
from types import MappingProxyType

from app.models.event import (
    AnalystVerdict, MoneyEvent, OfficialEvent, RulesUpdate, SessionEnd, SessionStart, parse_event,
)
from app.models.ledger import LedgerState
from app.models.response import ACK, ApiError, HttpReply
from app.models.session import PendingEvent, SessionState
from app.services.banking_engine import BankingEngine
from app.services.history_manager import ProcessedEvent, RequestIdentity
from app.services.rule_compiler import AsyncRuleCompiler, CompilationFailed, HybridRuleCompiler, RuleCompiler
from app.services.rule_engine import CompiledRules
from app.services.sequence_manager import REQUEST_BUDGET_SECONDS, next_pending
from app.services.session_manager import create_session, validate_account_references

logger = logging.getLogger(__name__)


def discard_late_compile(task: asyncio.Task) -> None:
    if not task.cancelled():
        task.exception()


@dataclass(frozen=True)
class EventResult:
    reply: HttpReply
    rules: CompiledRules | None = None
    ledger: LedgerState | None = None


class EventProcessor:
    def __init__(
        self, compiler: RuleCompiler | AsyncRuleCompiler | None = None, banking: BankingEngine | None = None
    ) -> None:
        self.sessions: dict[str, SessionState] = {}
        self._compiler = compiler if compiler is not None else HybridRuleCompiler()
        self._banking = banking if banking is not None else BankingEngine()

    async def process(self, payload: dict, arrived_at: float) -> HttpReply:
        loop = asyncio.get_running_loop()
        identity = RequestIdentity.from_payload(payload)
        session_id = payload.get("session_id")
        seq = payload.get("seq")
        session = self.sessions.get(session_id) if isinstance(session_id, str) else None
        event = None
        if session is None:
            event = parse_event(payload)
            if not isinstance(event, SessionStart):
                raise ApiError("UNKNOWN_SESSION")
            # Registry lookup and insertion have no suspension point on the app event loop.
            session = create_session(event)
            self.sessions[event.session_id] = session

        async with session.changed:
            previous = session.history.get(seq) if type(seq) is int else None
            if previous is not None:
                if identity != previous.identity:
                    raise ApiError("PAYLOAD_MISMATCH")
                return previous.reply

            pending = session.pending.get(seq) if type(seq) is int else None
            if pending is not None:
                if identity != pending.identity:
                    raise ApiError("PAYLOAD_MISMATCH")
            else:
                if event is None:
                    event = parse_event(payload)
                if event.seq < session.expected_seq:
                    raise ApiError("STALE_SEQ")
                if session.ended:
                    raise ApiError("INVALID_FIELD")
                validate_account_references(session, event)
                pending = PendingEvent(
                    event, identity, arrived_at, arrived_at + REQUEST_BUDGET_SECONDS,
                    loop.create_future(),
                )
                session.pending[event.seq] = pending
                if session.worker is None:
                    session.worker = asyncio.create_task(self._work(session))
                session.changed.notify_all()

        # A client disconnect must not cancel the event shared by other deliveries.
        return await asyncio.shield(pending.result)

    async def _work(self, session: SessionState) -> None:
        while True:
            async with session.changed:
                pending = await next_pending(session)
                if pending is None:
                    session.worker = None
                    return
                if session.ended:
                    del session.pending[pending.event.seq]
                    pending.result.set_result(HttpReply.error("INVALID_FIELD"))
                    continue
                if session.history and pending.event.ts <= session.history[next(reversed(session.history))].event.ts:
                    del session.pending[pending.event.seq]
                    pending.result.set_result(HttpReply.error("INVALID_FIELD"))
                    continue
                # Once dispatched, missing earlier slots cannot join this night.
                session.expected_seq = pending.event.seq
                deadline = min(item.deadline for item in session.pending.values())

            event = pending.event
            try:
                result = await self._dispatch(session, event, deadline)
                record = ProcessedEvent(event, pending.identity, result.reply)
            except Exception:
                logger.exception("Night Watch event processing failed")
                async with session.changed:
                    del session.pending[pending.event.seq]
                    pending.result.set_result(HttpReply(500, b'{"error":"INTERNAL_ERROR"}'))
                continue

            async with session.changed:
                # The result and frozen reply are prepared before publication. The only
                # night worker writes history and ledger here without yielding.
                session.history[event.seq] = record
                if result.ledger is not None:
                    session.ledger = result.ledger
                if result.rules is not None:
                    session.rules = result.rules
                if isinstance(event, SessionEnd):
                    session.ended = True
                session.expected_seq = event.seq + 1
                del session.pending[event.seq]
                pending.result.set_result(result.reply)

    async def _dispatch(
        self, session: SessionState, event: OfficialEvent, deadline: float
    ) -> EventResult:
        if isinstance(event, (SessionStart, RulesUpdate)):
            rules = event.config.rules if isinstance(event, SessionStart) else event.rules
            loop = asyncio.get_running_loop()
            remaining = deadline - loop.time()
            if remaining <= 0:
                return EventResult(HttpReply.error("COMPILATION_FAILED"))
            if hasattr(self._compiler, "compile_async"):
                compilation = self._compiler.compile_async(rules, deadline)
            else:
                compilation = asyncio.to_thread(self._compiler.compile, rules)
            task = asyncio.create_task(compilation)
            task.add_done_callback(discard_late_compile)
            try:
                # Shield the compiler so cancellation cleanup cannot delay the response.
                async with asyncio.timeout_at(deadline):
                    compiled = await asyncio.shield(task)
                if loop.time() >= deadline:
                    return EventResult(HttpReply.error("COMPILATION_FAILED"))
            except (CompilationFailed, TimeoutError):
                return EventResult(HttpReply.error("COMPILATION_FAILED"))
            except Exception:
                logger.exception("Night Watch ruleset compilation failed")
                return EventResult(HttpReply.error("COMPILATION_FAILED"))
            finally:
                if not task.done():
                    task.cancel()
            return EventResult(ACK, rules=compiled)

        if isinstance(event, MoneyEvent):
            decision, ledger = self._banking.decide(
                event, session.ledger, session.rules, session.config.hold_capacity_per_hour,
                MappingProxyType(session.history),
            )
            ledger.verify()
            return EventResult(HttpReply.decision(decision), ledger=ledger)

        if isinstance(event, AnalystVerdict):
            record = session.history.get(event.ref_seq)
            ledger = self._banking.resolve(event, record.event if record else None, session.ledger)
            ledger.verify()
            return EventResult(ACK, ledger=ledger)

        return EventResult(ACK)
