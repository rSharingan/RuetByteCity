"""Check ownership and prepare new sessions."""

from legacy_demo.app.models.event import Event
from legacy_demo.app.models.session import SessionState


class SessionConflict(ValueError):
    """A session ID already belongs to another account."""


def session_for_event(existing: SessionState | None, event: Event) -> SessionState:
    if existing is None:
        return SessionState(session_id=event.session_id, account_id=event.account_id)
    if existing.config is not None:
        if event.account_id not in {account.account_id for account in existing.accounts}:
            raise SessionConflict("Account is not configured for this session")
        return existing
    if existing.account_id != event.account_id:
        raise SessionConflict("Session belongs to a different account")
    return existing
