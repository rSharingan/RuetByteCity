"""Append an event to a session's acceptance order."""

from legacy_demo.app.models.session import SessionState


def append_event(session: SessionState, event_id: str) -> SessionState:
    return session.model_copy(update={"event_ids": (*session.event_ids, event_id)})
