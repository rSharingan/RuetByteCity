"""Initialize an isolated night and validate its account references."""

from app.models.event import MoneyEvent, OfficialEvent, SessionStart, Transfer
from app.models.ledger import LedgerState
from app.models.response import ApiError
from app.models.session import SessionState
from app.services.rule_engine import DefaultRules


def create_session(event: SessionStart) -> SessionState:
    return SessionState(
        session_id=event.session_id,
        config=event.config,
        customer_accounts={
            account.customer_id: account.account_id for account in event.config.accounts
        },
        ledger=LedgerState.open(event.config.accounts),
        rules=DefaultRules(event.config.rules.default),
    )


def validate_account_references(session: SessionState, event: OfficialEvent) -> None:
    if not isinstance(event, MoneyEvent):
        return
    if event.account_id not in session.accounts:
        raise ApiError("UNKNOWN_ACCOUNT")
    if isinstance(event, Transfer) and event.rail == "INTERNAL":
        receiver = event.counterparty.account_id
        if receiver not in session.accounts:
            raise ApiError("UNKNOWN_ACCOUNT")
        if receiver == event.account_id:
            raise ApiError("INVALID_FIELD")
    if session.customer_accounts.get(event.customer.id) != event.account_id:
        raise ApiError("INVALID_FIELD")
