"""Official keyword registry and history queries from Rule Language section 2."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property
from typing import Literal

from app.models.event import Event, MoneyEvent, RemittanceIn, SalaryCredit, Transfer

OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
EVENT_FIELDS = {
    "type": "enum: official event type",
    "amount": "integer: whole Taka on money events",
    "account_id": "string: customer's bank account on money events",
    "customer.id": "string: customer identifier",
    "customer.segment": "enum: STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY, GENERAL",
    "customer.age_band": "enum: 18-25, 26-35, 36-45, 46-59, 60+",
    "customer.account_age_days": "integer: days since the account was opened",
    "customer.last_active_days": "integer: days since the last activity before tonight",
    "customer.avg_monthly_out": "integer: average monthly outgoing Taka",
    "customer.home_geo": "string: customer's usual city or district",
    "geo": "string: event city or district on TRANSFER, MFS_CASHOUT, LOGIN",
    "device_id": "string: device on TRANSFER, LOGIN, PASSWORD_RESET",
    "rail": "enum: NPSB, BEFTN, RTGS, INTERNAL on TRANSFER",
    "memo": "nullable string: customer's exact memo on TRANSFER or MFS_CASHOUT",
    "counterparty.account_id": "string: TRANSFER payee account",
    "counterparty.bank": "string: TRANSFER payee bank",
    "counterparty.name": "string: TRANSFER payee name",
    "counterparty.first_seen": "nullable date string: date customer first paid the TRANSFER payee",
    "agent_id": "string: MFS cash-out agent",
    "card_id": "string: card on CARD_TXN",
    "merchant.id": "string: merchant identifier on CARD_TXN",
    "merchant.category": "string: merchant category on CARD_TXN",
    "merchant.country": "string: merchant country on CARD_TXN",
    "entry_mode": "enum: ONLINE or POS on CARD_TXN",
    "biller_category": "string: type of bill on BILL_PAY",
    "source": "string: salary payer on SALARY_CREDIT",
    "source_country": "string: origin country on REMITTANCE_IN",
    "success": "boolean: whether LOGIN succeeded",
    "old_device_id": "string: device before DEVICE_CHANGE",
    "new_device_id": "string: device after DEVICE_CHANGE",
    "method": "string: method of PASSWORD_RESET",
    "beneficiary.account_id": "string: payee account on BENEFICIARY_ADD",
    "beneficiary.bank": "string: saved payee's bank on BENEFICIARY_ADD",
    "beneficiary.name": "string: saved payee's name on BENEFICIARY_ADD",
    "ref_seq": "integer: referenced sequence on ANALYST_VERDICT",
    "verdict": "enum: FRAUD or LEGIT on ANALYST_VERDICT",
}
BUILTINS = {
    "account.balance": "pre-event available balance (whole Taka, money-out only)",
    "txn.hour": "Dhaka clock hour 0–23 (money-out only)",
    "txn.geo_is_home": "event geo equals customer home geo (money-out with geo only)",
    "txn.amount_pct_of_monthly_avg": "amount times 100 divided by max(1, average monthly outgoing), rounded down (money-out only)",
    "counterparty.is_new": "transfer payee the customer has never paid before (first_seen is null)",
    "counterparty.first_seen_days": "Dhaka calendar days since this payee was first paid (transfer only)",
    "counterparty.confirmed_fraud": "analysts confirmed the transfer payee as fraudulent earlier in this night",
    "counterparty.mins_since_beneficiary_add": "whole minutes since latest earlier beneficiary addition for this customer and payee (transfer only)",
}


@dataclass(frozen=True)
class HistoryFeature:
    types: tuple[str, ...]
    key: str
    minutes: int | None
    aggregation: Literal["count", "sum", "max", "distinct", "last", "since"] = "count"
    value: str = "amount"
    include_current: bool = False
    filter_field: str | None = None
    filter_op: Literal["eq", "gte", "lte"] = "eq"
    filter_value: bool | int | None = None


TRANSFER = ("TRANSFER",)
CARD = ("CARD_TXN",)
CASH = ("MFS_CASHOUT",)
LOGIN = ("LOGIN",)
RESET = ("PASSWORD_RESET",)
DEVICE = ("DEVICE_CHANGE",)
ACCOUNT = "account_id"
CUSTOMER = "customer.id"
PAYEE = "counterparty.account_id"
FAILED = {"filter_field": "success", "filter_value": False}

FEATURES = {
    "f.agents_90m": HistoryFeature(CASH, ACCOUNT, 90, "distinct", "agent_id", True),
    "f.bills_20m": HistoryFeature(("BILL_PAY",), ACCOUNT, 20),
    "f.card_30m": HistoryFeature(CARD, "card_id", 30),
    "f.card_cnt_5m": HistoryFeature(CARD, "card_id", 5),
    "f.card_count_10m": HistoryFeature(CARD, "card_id", 10),
    "f.card_max_120m": HistoryFeature(CARD, "card_id", 120, "max", include_current=True),
    "f.card_max_30m": HistoryFeature(CARD, "card_id", 30, "max"),
    "f.card_txn_15m": HistoryFeature(CARD, "card_id", 15),
    "f.cash_count_60m": HistoryFeature(CASH, CUSTOMER, 60),
    "f.cash_max_45m": HistoryFeature(CASH, ACCOUNT, 45, "max"),
    "f.cashouts_10m": HistoryFeature(CASH, ACCOUNT, 10),
    "f.cp_senders_30m": HistoryFeature(TRANSFER, PAYEE, 30, "distinct", ACCOUNT, True),
    "f.cust_amt_60m": HistoryFeature(TRANSFER + LOGIN, CUSTOMER, 60, "sum"),
    "f.dev_big_60m": HistoryFeature(TRANSFER + CASH, "device_id", 60, filter_field="amount", filter_op="gte", filter_value=10000),
    "f.dev_fail_30m": HistoryFeature(LOGIN, "device_id", 30, **FAILED),
    "f.dev_people_60m": HistoryFeature(LOGIN + TRANSFER, "device_id", 60, "distinct", CUSTOMER),
    "f.devices_60m": HistoryFeature(LOGIN, CUSTOMER, 60, "distinct", "device_id"),
    "f.failed_25m": HistoryFeature(LOGIN, CUSTOMER, 25, **FAILED),
    "f.last_memo": HistoryFeature(TRANSFER, ACCOUNT, None, "last", "memo"),
    "f.last_out_memo": HistoryFeature(TRANSFER + CASH, ACCOUNT, None, "last", "memo"),
    "f.last_reset_method": HistoryFeature(RESET, CUSTOMER, None, "last", "method"),
    "f.mins_since_device_change": HistoryFeature(DEVICE, CUSTOMER, None, "since"),
    "f.mins_since_fail": HistoryFeature(LOGIN, CUSTOMER, None, "since", **FAILED),
    "f.mins_since_login": HistoryFeature(LOGIN, CUSTOMER, None, "since", filter_field="success", filter_value=True),
    "f.mins_since_out": HistoryFeature(OUT, ACCOUNT, None, "since"),
    "f.mins_since_reset": HistoryFeature(RESET, CUSTOMER, None, "since"),
    "f.mins_since_sim_swap": HistoryFeature(("SIM_SWAP",), CUSTOMER, None, "since"),
    "f.new_device": HistoryFeature(DEVICE, CUSTOMER, None, "last", "new_device_id"),
    "f.out_cnt_60m": HistoryFeature(OUT, ACCOUNT, 60),
    "f.out_new_sum_90m": HistoryFeature(TRANSFER, ACCOUNT, 90, "sum", filter_field="counterparty.first_seen"),
    "f.out_sum_30m_inc": HistoryFeature(OUT, ACCOUNT, 30, "sum", include_current=True),
    "f.payers_60m": HistoryFeature(TRANSFER, PAYEE, 60, "distinct", ACCOUNT),
    "f.senders_15m": HistoryFeature(TRANSFER, PAYEE, 15, "distinct", ACCOUNT, True),
    "f.senders_to_cp_60m": HistoryFeature(TRANSFER, PAYEE, 60, "distinct", ACCOUNT, True),
    "f.small_card_10m": HistoryFeature(CARD, "card_id", 10, filter_field="amount", filter_op="lte", filter_value=100),
    "f.tr_max_60m": HistoryFeature(TRANSFER, ACCOUNT, 60, "max"),
    **{f"f.failed_logins_{n}m": HistoryFeature(LOGIN, CUSTOMER, n, **FAILED) for n in (20, 30, 45, 60)},
    **{f"f.out_count_{n}m": HistoryFeature(OUT, ACCOUNT, n) for n in (10, 15, 20, 25, 30)},
    **{f"f.out_sum_{n}m": HistoryFeature(OUT, ACCOUNT, n, "sum") for n in (15, 30, 60, 90)},
}


def transaction_amount(event: MoneyEvent) -> int:
    return event.amount


def field_value(event: Event, path: str):
    value = event
    for name in path.split("."):
        value = getattr(value, name, None)
    return value


def matches_filter(feature: HistoryFeature, event: Event) -> bool:
    if feature.filter_field is None:
        return True
    value = field_value(event, feature.filter_field)
    expected = feature.filter_value
    if feature.filter_op == "eq":
        return type(value) is type(expected) and value == expected
    if type(value) is not int or type(expected) is not int:
        return False
    return value >= expected if feature.filter_op == "gte" else value <= expected


class FactReader:
    def __init__(self, event, context):
        self.event = event
        self.context = context
        self.now = datetime.fromisoformat(event.ts)
        self.values = {}

    @cached_property
    def earlier(self):
        return tuple(
            (item.event, datetime.fromisoformat(item.event.ts))
            for seq, item in self.context.history.items() if seq < self.event.seq
        )

    def read(self, name):
        if name not in self.values:
            self.values[name] = self._read(name)
        return self.values[name]

    def _read(self, name):
        event = self.event
        if name.startswith("event.") and name[6:] in EVENT_FIELDS:
            return field_value(event, name[6:])
        if name in FEATURES:
            return self._history(FEATURES[name])
        if not isinstance(event, MoneyEvent) or isinstance(event, (SalaryCredit, RemittanceIn)):
            return None
        if name == "account.balance":
            return self.context.available_balance
        if name == "txn.hour":
            return self.now.hour
        if name == "txn.geo_is_home":
            geo = getattr(event, "geo", None)
            return None if geo is None else geo == event.customer.home_geo
        if name == "txn.amount_pct_of_monthly_avg":
            return event.amount * 100 // max(1, event.customer.avg_monthly_out)
        if not isinstance(event, Transfer):
            return None
        payee = event.counterparty
        if name == "counterparty.is_new":
            return payee.first_seen is None
        if name == "counterparty.first_seen_days":
            return None if payee.first_seen is None else (self.now.date() - date.fromisoformat(payee.first_seen)).days
        if name == "counterparty.confirmed_fraud":
            return payee.account_id in self.context.confirmed_fraud_payees
        if name == "counterparty.mins_since_beneficiary_add":
            for past, ts in reversed(self.earlier):
                if (past.type == "BENEFICIARY_ADD" and past.customer.id == event.customer.id
                        and past.beneficiary.account_id == payee.account_id and ts <= self.now):
                    return (self.now - ts) // timedelta(minutes=1)
        return None

    def _history(self, spec):
        key = field_value(self.event, spec.key)
        if key is None:
            return None
        lower = self.now - timedelta(minutes=spec.minutes) if spec.minutes is not None else None
        candidates = self.earlier
        if spec.include_current:
            candidates = (*candidates, (self.event, self.now))
        selected = [
            (event, ts) for event, ts in candidates
            if event.type in spec.types and ts <= self.now and (lower is None or lower <= ts)
            and type(field_value(event, spec.key)) is type(key)
            and field_value(event, spec.key) == key and matches_filter(spec, event)
        ]
        if spec.aggregation == "count":
            return len(selected)
        if spec.aggregation == "since":
            return (self.now - selected[-1][1]) // timedelta(minutes=1) if selected else None
        if spec.aggregation == "last":
            return field_value(selected[-1][0], spec.value) if selected else None
        values = [value for event, _ in selected if (value := field_value(event, spec.value)) is not None]
        if spec.aggregation == "distinct":
            return len({(type(value), value) for value in values})
        if spec.aggregation == "sum":
            return sum(values)
        return max(values, default=None)
