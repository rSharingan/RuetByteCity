"""Canonical event factories shared by foundation tests."""

from copy import deepcopy

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
CUSTOMER = {
    "id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 50,
    "last_active_days": 0, "avg_monthly_out": 3000, "home_geo": "Dhaka",
}
PAYEE = {"account_id": "A-2", "bank": "Byte City Bank", "name": "Receiver"}
MONEY = {"customer": CUSTOMER, "account_id": "A-1", "amount": 120}
EVENT_FIELDS = {
    "LOGIN": {"customer": CUSTOMER, "device_id": "D-1", "geo": "Dhaka", "success": True},
    "SIM_SWAP": {"customer": CUSTOMER},
    "DEVICE_CHANGE": {"customer": CUSTOMER, "old_device_id": "D-1", "new_device_id": "D-2"},
    "PASSWORD_RESET": {"customer": CUSTOMER, "device_id": "D-1", "method": "SMS_OTP"},
    "BENEFICIARY_ADD": {"customer": CUSTOMER, "beneficiary": PAYEE},
    "TRANSFER": {
        **MONEY, "rail": "INTERNAL", "device_id": "D-1", "geo": "Dhaka",
        "counterparty": {**PAYEE, "first_seen": None},
    },
    "MFS_CASHOUT": {**MONEY, "agent_id": "M-1", "geo": "Dhaka"},
    "CARD_TXN": {
        **MONEY, "card_id": "CARD-1", "entry_mode": "POS",
        "merchant": {"id": "SHOP-1", "category": "GROCERY", "country": "BD"},
    },
    "BILL_PAY": {**MONEY, "biller_category": "ELECTRICITY"},
    "SALARY_CREDIT": {**MONEY, "source": "Employer"},
    "REMITTANCE_IN": {**MONEY, "source_country": "AE"},
    "ANALYST_VERDICT": {"ref_seq": 1, "verdict": "LEGIT"},
    "SESSION_END": {},
}
MONEY_TYPES = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY", "SALARY_CREDIT", "REMITTANCE_IN"}


def ruleset(decision="APPROVE", *, enabled=False):
    return {
        "version": "R-1",
        "default": {"decision": decision, "reason": "NONE"},
        "rules": [{"id": "R-1", "priority": 1, "enabled": True, "text": "English rule"}]
        if enabled else [],
    }


def event(kind, seq=2, session="S-1", **fields):
    ts = f"2026-12-10T22:30:{seq:02d}+06:00"
    return {
        "session_id": session, "seq": seq, "type": kind, "ts": ts, "received_at": ts,
        **deepcopy(EVENT_FIELDS.get(kind, {})), **fields,
    }


def start(session="S-1", *, gap=100, opening=1000, rules=None):
    config = {
        "night_start": "2026-12-10T22:30:00+06:00",
        "night_end": "2026-12-11T04:00:00+06:00",
        "hold_capacity_per_hour": 5,
        "gap_timeout_ms": gap,
        "accounts": [
            {"account_id": "A-1", "customer_id": "C-1", "balance": opening},
            {"account_id": "A-2", "customer_id": "C-2", "balance": 200},
        ],
        "rules": rules if rules is not None else ruleset(),
    }
    return event("SESSION_START", 1, session, config=config)


def send(client, payload):
    return client.post("/decide", json=payload)
