"""Coordinate decisions and publish complete state updates."""

from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic

from app.models.event import Event
from app.models.response import DecisionResponse
from app.models.session import SessionState
from app.services.banking_engine import prepare_hold
from app.services.feature_engine import extract_features, resolve_facts
from app.services.history_manager import ProcessedEvent, session_history
from app.services.hold_manager import Hold
from app.services.rule_engine import evaluate_rules
from app.services.rule_parser import Rule
from app.services.sequence_manager import append_event
from app.services.session_manager import session_for_event


@dataclass(frozen=True)
class _State:
    """A published snapshot. The processor never mutates its dictionaries."""

    sessions: dict[str, SessionState] = field(default_factory=dict)
    events: dict[str, ProcessedEvent] = field(default_factory=dict)
    holds: dict[str, Hold] = field(default_factory=dict)


class EventProcessor:
    def __init__(
        self, rules: tuple[Rule, ...], clock: Callable[[], float] = monotonic
    ) -> None:
        self._rules = rules
        self._clock = clock
        self._lock = Lock()
        self._state = _State()

    def process(self, event: Event) -> DecisionResponse:
        with self._lock:
            state = self._state
            previous = state.events.get(event.event_id)
            if previous is not None:
                return previous.retry(event)

            session = session_for_event(state.sessions.get(event.session_id), event)
            now = self._clock()
            prior_events = session_history(session, state.events)
            extract_features(event, prior_events, now=now)
            facts = resolve_facts(event, (record.event for record in prior_events))
            evaluation = evaluate_rules(facts, self._rules)
            session = append_event(session, event.event_id)
            response = DecisionResponse(decision=evaluation.decision)
            hold = prepare_hold(evaluation.decision, self._clock)
            holds = state.holds if hold is None else {**state.holds, event.event_id: hold}

            processed = ProcessedEvent(
                event, response, accepted_at=now, evaluation=evaluation
            )
            self._state = _State(
                sessions={**state.sessions, event.session_id: session},
                events={**state.events, event.event_id: processed},
                holds=holds,
            )
            return response

    def is_hold_active(self, event_id: str) -> bool:
        with self._lock:
            hold = self._state.holds.get(event_id)
            return hold is not None and hold.is_active(self._clock())
