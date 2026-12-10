"""Official Night Watch event schema and request validation."""

import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from app.models.response import ApiError
from app.services.rule_parser import EnglishRuleset


def bangladesh_time(value: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+06:00", value):
        raise ValueError("Expected Bangladesh time with whole seconds")
    datetime.fromisoformat(value)
    return value


def calendar_date(value: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected a calendar date")
    date.fromisoformat(value)
    return value


Timestamp = Annotated[str, AfterValidator(bangladesh_time)]
CalendarDate = Annotated[str, AfterValidator(calendar_date)]
PositiveInt = Annotated[int, Field(gt=0)]
NonnegativeInt = Annotated[int, Field(ge=0)]
Memo = str | None


class InputModel(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="ignore")


class Customer(InputModel):
    id: str
    segment: Literal["STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"]
    age_band: Literal["18-25", "26-35", "36-45", "46-59", "60+"]
    account_age_days: NonnegativeInt
    last_active_days: NonnegativeInt
    avg_monthly_out: NonnegativeInt
    home_geo: str


class Beneficiary(InputModel):
    account_id: str
    bank: str
    name: str


class Counterparty(Beneficiary):
    first_seen: CalendarDate | None


class Merchant(InputModel):
    id: str
    category: str
    country: str


class AccountConfig(InputModel):
    account_id: str
    customer_id: str
    balance: NonnegativeInt


class NightConfig(InputModel):
    night_start: Timestamp
    night_end: Timestamp
    hold_capacity_per_hour: NonnegativeInt
    gap_timeout_ms: NonnegativeInt
    accounts: list[AccountConfig]
    rules: EnglishRuleset

    @model_validator(mode="after")
    def validate_night(self) -> "NightConfig":
        if self.night_end <= self.night_start:
            raise ValueError("Night end must follow night start")
        if len({item.account_id for item in self.accounts}) != len(self.accounts):
            raise ValueError("Account IDs must be unique within a night")
        if len({item.customer_id for item in self.accounts}) != len(self.accounts):
            raise ValueError("Each customer has one account")
        return self


class Event(InputModel):
    session_id: str
    seq: PositiveInt
    type: str
    ts: Timestamp
    received_at: Timestamp

    @model_validator(mode="after")
    def validate_envelope(self) -> "Event":
        if (self.seq == 1) != (self.type == "SESSION_START"):
            raise ValueError("Sequence 1 is reserved for SESSION_START")
        if self.received_at < self.ts:
            raise ValueError("Delivery timestamp predates the event")
        return self


class SessionStart(Event):
    type: Literal["SESSION_START"]
    config: NightConfig


class SessionEnd(Event):
    type: Literal["SESSION_END"]


class RulesUpdate(Event):
    type: Literal["RULES_UPDATE"]
    rules: EnglishRuleset


class CustomerEvent(Event):
    customer: Customer


class Login(CustomerEvent):
    type: Literal["LOGIN"]
    device_id: str
    geo: str
    success: bool


class SimSwap(CustomerEvent):
    type: Literal["SIM_SWAP"]


class DeviceChange(CustomerEvent):
    type: Literal["DEVICE_CHANGE"]
    old_device_id: str
    new_device_id: str


class PasswordReset(CustomerEvent):
    type: Literal["PASSWORD_RESET"]
    device_id: str
    method: str


class BeneficiaryAdd(CustomerEvent):
    type: Literal["BENEFICIARY_ADD"]
    beneficiary: Beneficiary


class MoneyEvent(CustomerEvent):
    account_id: str
    amount: PositiveInt


class Transfer(MoneyEvent):
    type: Literal["TRANSFER"]
    rail: Literal["NPSB", "BEFTN", "RTGS", "INTERNAL"]
    device_id: str
    geo: str
    counterparty: Counterparty
    memo: Memo = None


class MfsCashout(MoneyEvent):
    type: Literal["MFS_CASHOUT"]
    agent_id: str
    geo: str
    memo: Memo = None


class CardTransaction(MoneyEvent):
    type: Literal["CARD_TXN"]
    card_id: str
    merchant: Merchant
    entry_mode: Literal["ONLINE", "POS"]


class BillPay(MoneyEvent):
    type: Literal["BILL_PAY"]
    biller_category: str


class SalaryCredit(MoneyEvent):
    type: Literal["SALARY_CREDIT"]
    source: str


class RemittanceIn(MoneyEvent):
    type: Literal["REMITTANCE_IN"]
    source_country: str


class AnalystVerdict(Event):
    type: Literal["ANALYST_VERDICT"]
    ref_seq: PositiveInt
    verdict: Literal["FRAUD", "LEGIT"]


OfficialEvent = Annotated[
    SessionStart | SessionEnd | RulesUpdate | Login | SimSwap | DeviceChange | PasswordReset
    | BeneficiaryAdd | Transfer | MfsCashout | CardTransaction | BillPay | SalaryCredit
    | RemittanceIn | AnalystVerdict,
    Field(discriminator="type"),
]
EVENT_ADAPTER = TypeAdapter(OfficialEvent)


def parse_event(payload: dict) -> OfficialEvent:
    if payload.get("type") is None:
        raise ApiError("MISSING_FIELD")
    if not isinstance(payload["type"], str):
        raise ApiError("INVALID_FIELD")
    try:
        return EVENT_ADAPTER.validate_python(payload)
    except ValidationError as exc:
        for error in exc.errors():
            kind = error["type"]
            if kind == "union_tag_invalid":
                raise ApiError("UNKNOWN_TYPE") from exc
            if kind == "missing" or error.get("input") is None:
                raise ApiError("MISSING_FIELD") from exc
        raise ApiError("INVALID_FIELD") from exc
