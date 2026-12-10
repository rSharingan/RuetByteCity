"""Plan financial changes from the current night ledger without mutating it."""

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from app.models.event import (
    AnalystVerdict, MoneyEvent, OfficialEvent, RemittanceIn, SalaryCredit, Transfer,
)
from app.models.ledger import AccountState, Hold, HoldStatus, LedgerState, dhaka_hour
from app.models.response import DecisionResponse, FreezeAction, Reason
from app.services.history_manager import ProcessedEvent
from app.services.rule_engine import CompiledRules, RuleContext


def _update_account(ledger: LedgerState, account: AccountState) -> LedgerState:
    return replace(ledger, accounts=MappingProxyType({**ledger.accounts, account.account_id: account}))


def _finalize_debit(
    ledger: LedgerState, sender: AccountState, receiver_id: str | None, amount: int
) -> LedgerState:
    """The sender already includes any reservation removed by capture."""
    debited = replace(sender, posted_balance=sender.posted_balance - amount)
    if receiver_id is None:
        return replace(
            _update_account(ledger, debited),
            finalized_external_debits=ledger.finalized_external_debits + amount,
        )
    receiver = ledger.accounts[receiver_id]
    credited = replace(receiver, posted_balance=receiver.posted_balance + amount)
    return replace(ledger, accounts=MappingProxyType({
        **ledger.accounts,
        sender.account_id: debited,
        receiver_id: credited,
    }))


class BankingEngine:
    def decide(
        self,
        event: MoneyEvent,
        ledger: LedgerState,
        rules: CompiledRules,
        capacity: int,
        history: Mapping[int, ProcessedEvent],
    ) -> tuple[DecisionResponse, LedgerState]:
        account = ledger.accounts[event.account_id]
        amount = event.amount
        if isinstance(event, (SalaryCredit, RemittanceIn)):
            credited = replace(account, posted_balance=account.posted_balance + amount)
            return DecisionResponse(
                decision="APPROVE",
                balance_after=credited.available_balance,
                explanation=f"Credited {amount} Taka from {event.type}.",
            ), replace(
                _update_account(ledger, credited), external_credits=ledger.external_credits + amount
            )
        if account.frozen:
            return DecisionResponse(
                decision="DECLINE",
                reason_codes=("ACCOUNT_FROZEN",),
                balance_after=account.available_balance,
                explanation="The source account is frozen.",
            ), ledger
        if account.available_balance < amount:
            return DecisionResponse(
                decision="DECLINE",
                reason_codes=("INSUFFICIENT_FUNDS",),
                balance_after=account.available_balance,
                explanation="The amount exceeds the available balance.",
            ), ledger

        context = RuleContext(account.available_balance, history, ledger.confirmed_fraud_payees)
        evaluation = rules.evaluate(event, context)
        decision = evaluation.decision
        reasons: tuple[Reason, ...] = evaluation.reason_codes
        actions: tuple[FreezeAction, ...] = ()
        if evaluation.explanation:
            explanation = evaluation.explanation
        elif evaluation.matched_rules:
            explanation = f"{decision} by {', '.join(evaluation.matched_rules)} ({', '.join(reasons)})."
        else:
            explanation = f"{decision} by the active ruleset default ({', '.join(reasons)})."

        hour = dhaka_hour(event.ts)
        issued = ledger.hourly_holds.get(hour, 0)
        if decision == "HOLD" and issued >= capacity:
            decision = "APPROVE"
            reasons = ("HOLD_CAPACITY_EXCEEDED",)
            explanation += " Hourly analyst capacity was exhausted, so the payment was approved."

        transfer = event if isinstance(event, Transfer) else None
        receiver_id = (
            transfer.counterparty.account_id if transfer and transfer.rail == "INTERNAL" else None
        )
        if decision == "APPROVE":
            ledger = _finalize_debit(ledger, account, receiver_id, amount)
        elif decision == "HOLD":
            hold = Hold(
                session_id=event.session_id,
                original_seq=event.seq,
                sender_account_id=event.account_id,
                receiver_account_id=receiver_id,
                amount=amount,
                event_type=event.type,
                rail=transfer.rail if transfer else None,
                created_at=event.ts,
            )
            reserved = replace(account, reserved_balance=account.reserved_balance + amount)
            ledger = replace(
                _update_account(ledger, reserved),
                holds=MappingProxyType({**ledger.holds, event.seq: hold}),
                hourly_holds=MappingProxyType({**ledger.hourly_holds, hour: issued + 1}),
            )
        elif decision == "DECLINE" and evaluation.matched_rules and evaluation.freeze_requested:
            actions = (FreezeAction(account_id=account.account_id),)
            ledger = _update_account(ledger, replace(account, frozen=True))
            explanation += " A matched rule froze the source account."

        return DecisionResponse(
            decision=decision,
            reason_codes=reasons,
            matched_rules=evaluation.matched_rules,
            actions=actions,
            balance_after=ledger.accounts[event.account_id].available_balance,
            facts=evaluation.facts,
            explanation=explanation,
        ), ledger

    def resolve(
        self, event: AnalystVerdict, original: OfficialEvent | None, ledger: LedgerState
    ) -> LedgerState:
        if original is None or event.ref_seq >= event.seq:
            return ledger

        if event.verdict == "FRAUD" and isinstance(original, Transfer):
            payee = original.counterparty.account_id
            if payee not in ledger.confirmed_fraud_payees:
                ledger = replace(ledger, confirmed_fraud_payees=ledger.confirmed_fraud_payees | {payee})

        # A hold is only created for a final HOLD and is keyed by the original sequence.
        hold = ledger.holds.get(event.ref_seq)
        if hold is None or hold.status != "OPEN":
            return ledger

        sender = ledger.accounts[hold.sender_account_id]
        sender = replace(sender, reserved_balance=sender.reserved_balance - hold.amount)
        status: HoldStatus
        if event.verdict == "LEGIT":
            ledger = _finalize_debit(ledger, sender, hold.receiver_account_id, hold.amount)
            status = "CAPTURED"
        else:
            ledger = _update_account(ledger, sender)
            status = "RELEASED"

        resolved = replace(hold, status=status, resolved_at=event.ts, resolution_seq=event.seq)
        return replace(ledger, holds=MappingProxyType({**ledger.holds, hold.original_seq: resolved}))
