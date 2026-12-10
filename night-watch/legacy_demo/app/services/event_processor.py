"""Coordinate sequenced decisions and per-session ruleset lifecycle updates."""

from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic

from legacy_demo.app.models.event import Event
from legacy_demo.app.models.response import Decision, DecisionResponse
from legacy_demo.app.models.session import RulesUpdate, RulesetDefinition, SessionStart, SessionState
from legacy_demo.app.services.banking_engine import prepare_hold
from legacy_demo.app.services.feature_engine import extract_features, resolve_facts
from legacy_demo.app.services.history_manager import ProcessedEvent, session_history
from legacy_demo.app.services.hold_manager import Hold
from legacy_demo.app.services.rule_compiler import compile_rules
from legacy_demo.app.services.rule_engine import evaluate_rules
from legacy_demo.app.services.rule_parser import Rule, RuleCompilationError, parse_english_rules
from legacy_demo.app.services.sequence_manager import append_event
from legacy_demo.app.services.session_manager import session_for_event

ACK_BODY: dict[str, object] = {
    "decision": "ACK",
    "reason_codes": ["NONE"],
    "matched_rules": [],
    "actions": [],
}
COMPILATION_FAILED_BODY: dict[str, str] = {"error": "COMPILATION_FAILED"}


class SequenceConflict(ValueError):
    """A sequence position conflicts with prior or missing work."""


@dataclass(frozen=True)
class ControlResponse:
    status_code: int
    body: dict[str, object] | dict[str, str]


@dataclass(frozen=True)
class _LifecycleRecord:
    request: SessionStart | RulesUpdate
    response: ControlResponse
    compiled_rules: tuple[Rule, ...] | None


@dataclass(frozen=True)
class _State:
    """A published snapshot. The processor never mutates its dictionaries."""

    sessions: dict[str, SessionState] = field(default_factory=dict)
    events: dict[str, ProcessedEvent] = field(default_factory=dict)
    holds: dict[str, Hold] = field(default_factory=dict)
    lifecycle: dict[tuple[str, int], _LifecycleRecord] = field(default_factory=dict)


def _default_decision(ruleset: RulesetDefinition) -> Decision:
    return {
        "APPROVE": "allow",
        "HOLD": "hold",
        "DECLINE": "block",
    }[ruleset.default.decision]


def _compile_ruleset(ruleset: RulesetDefinition) -> tuple[Rule, ...] | None:
    try:
        return compile_rules(parse_english_rules(ruleset.rules))
    except (RuleCompilationError, ValueError):
        return None


def _control_response(compiled: tuple[Rule, ...] | None) -> ControlResponse:
    if compiled is None:
        return ControlResponse(422, COMPILATION_FAILED_BODY)
    return ControlResponse(200, ACK_BODY)


class EventProcessor:
    def __init__(
        self, rules: tuple[Rule, ...] = (), clock: Callable[[], float] = monotonic
    ) -> None:
        # Development fallback for legacy requests without SESSION_START.
        self._rules = rules
        self._clock = clock
        self._lock = Lock()
        self._state = _State()

    def process_session_start(self, request: SessionStart) -> ControlResponse:
        with self._lock:
            state = self._state
            key = (request.session_id, request.seq)
            previous = state.lifecycle.get(key)
            if previous is not None:
                if previous.request != request:
                    raise SequenceConflict("Sequence already contains another payload")
                return previous.response
            if request.session_id in state.sessions:
                raise SequenceConflict("Session already exists")

            compiled = _compile_ruleset(request.config.rules)
            response = _control_response(compiled)
            session = SessionState(
                session_id=request.session_id,
                config=request.config,
                accounts=request.config.accounts,
                active_ruleset_version=(
                    request.config.rules.version if compiled is not None else None
                ),
                active_rules=compiled or (),
                default_decision=_default_decision(request.config.rules),
                default_reason=request.config.rules.default.reason,
                next_seq=request.seq + 1,
            )
            record = _LifecycleRecord(request, response, compiled)
            self._state = _State(
                sessions={**state.sessions, request.session_id: session},
                events=state.events,
                holds=state.holds,
                lifecycle={**state.lifecycle, key: record},
            )
            return response

    def process_rules_update(self, request: RulesUpdate) -> ControlResponse:
        with self._lock:
            state = self._state
            session = state.sessions.get(request.session_id)
            if session is None or session.config is None:
                raise SequenceConflict("Session does not exist")

            key = (request.session_id, request.seq)
            previous = state.lifecycle.get(key)
            if previous is not None:
                if previous.request != request:
                    raise SequenceConflict("Sequence already contains another payload")
                return previous.response
            if session.next_seq is None or request.seq < session.next_seq:
                raise SequenceConflict("Sequence has already been consumed")

            compiled = _compile_ruleset(request.rules)
            response = _control_response(compiled)
            record = _LifecycleRecord(request, response, compiled)
            lifecycle = {**state.lifecycle, key: record}
            if request.seq == session.next_seq:
                session = self._apply_update(session, record)
                session = self._drain_updates(session, lifecycle)

            self._state = _State(
                sessions={**state.sessions, request.session_id: session},
                events=state.events,
                holds=state.holds,
                lifecycle=lifecycle,
            )
            return response

    def _apply_update(
        self, session: SessionState, record: _LifecycleRecord
    ) -> SessionState:
        assert isinstance(record.request, RulesUpdate)
        changes: dict[str, object] = {"next_seq": record.request.seq + 1}
        if record.compiled_rules is not None:
            changes.update(
                {
                    "active_ruleset_version": record.request.rules.version,
                    "active_rules": record.compiled_rules,
                    "default_decision": _default_decision(record.request.rules),
                    "default_reason": record.request.rules.default.reason,
                }
            )
        return session.model_copy(update=changes)

    def _drain_updates(
        self,
        session: SessionState,
        lifecycle: dict[tuple[str, int], _LifecycleRecord],
    ) -> SessionState:
        while session.next_seq is not None:
            record = lifecycle.get((session.session_id, session.next_seq))
            if record is None or not isinstance(record.request, RulesUpdate):
                break
            session = self._apply_update(session, record)
        return session

    def process(self, event: Event) -> DecisionResponse:
        with self._lock:
            state = self._state
            event_key = event.history_key
            previous = state.events.get(event_key)
            if previous is not None:
                return previous.retry(event)

            session = session_for_event(state.sessions.get(event.session_id), event)
            managed = session.config is not None
            if managed:
                if event.seq is None:
                    raise SequenceConflict("Sequenced session events require seq")
                if session.next_seq != event.seq:
                    raise SequenceConflict("Event is not at the next sequence position")

            prior_events = (
                (
                    state.events[event_id]
                    for event_id in session.event_ids
                    if event_id in state.events
                )
                if managed
                else (
                    processed
                    for processed in state.events.values()
                    if processed.event.session_id == event.session_id
                )
            )
            prior_records = tuple(prior_events)
            now = self._clock()
            extract_features(event, prior_records, now=now)
            facts = resolve_facts(event, (record.event for record in prior_records))
            rules = session.active_rules if managed else self._rules
            default_decision = session.default_decision if managed else "allow"
            evaluation = evaluate_rules(facts, rules, default_decision)
            session = append_event(session, event_key)
            if managed:
                session = session.model_copy(update={"next_seq": event.seq + 1})
                session = self._drain_updates(session, state.lifecycle)

            response = DecisionResponse(decision=evaluation.decision)
            hold = prepare_hold(evaluation.decision, self._clock)
            holds = state.holds if hold is None else {**state.holds, event_key: hold}
            self._state = _State(
                sessions={**state.sessions, event.session_id: session},
                events={
                    **state.events,
                    event_key: ProcessedEvent(
                        event, response, accepted_at=now, evaluation=evaluation
                    ),
                },
                holds=holds,
                lifecycle=state.lifecycle,
            )
            return response

    def is_hold_active(self, event_id: str) -> bool:
        with self._lock:
            hold = self._state.holds.get(event_id)
            return hold is not None and hold.is_active(self._clock())
