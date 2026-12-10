"""Strict, immutable abstract syntax for the official Rule Language."""

import operator
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from app.models.response import BankDecision, RuleReason

Scalar = str | int | bool | None
DECISIONS = ("APPROVE", "HOLD", "DECLINE")
REASONS = (
    "NONE", "ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING", "DORMANT_REACTIVATION",
)
ORDER = {"gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le}
OPERATORS = frozenset(("eq", "neq", "in", "not_in", "contains_any", "is_missing", *ORDER))


@dataclass(frozen=True)
class Condition:
    kind: Literal["all", "any", "not", "leaf"]
    children: tuple["Condition", ...] = ()
    fact: str = ""
    op: str = ""
    value: Scalar | tuple[Scalar, ...] = None

    @property
    def keywords(self) -> frozenset[str]:
        if self.kind == "leaf":
            return frozenset((self.fact,))
        return frozenset().union(*(child.keywords for child in self.children))

    def matches(self, read) -> bool:
        if self.kind == "all":
            return all(child.matches(read) for child in self.children)
        if self.kind == "any":
            return any(child.matches(read) for child in self.children)
        if self.kind == "not":
            return not self.children[0].matches(read)

        value = read(self.fact)
        if self.op == "is_missing":
            return value is None
        if value is None:
            return False
        if self.op in ORDER:
            return type(value) is int and type(self.value) is int and ORDER[self.op](value, self.value)
        if self.op in ("eq", "neq"):
            return type(value) is type(self.value) and ((value == self.value) == (self.op == "eq"))
        if self.op in ("in", "not_in"):
            found = any(type(value) is type(item) and value == item for item in self.value)
            return found == (self.op == "in")
        if self.op == "contains_any" and isinstance(value, str):
            text = folded(value)
            return any(folded(item) in text for item in self.value)
        return False


def folded(value: str) -> str:
    return unicodedata.normalize("NFC", value).lower()


def parse_condition(node: object, depth: int = 1) -> Condition:
    if depth > 5 or type(node) is not dict:
        raise ValueError("Invalid condition structure")
    if node.keys() in ({"all"}, {"any"}):
        kind, children = next(iter(node.items()))
        if type(children) is not list:
            raise ValueError("Invalid condition group")
        return Condition(kind, tuple(parse_condition(child, depth + 1) for child in children))
    if node.keys() == {"not"}:
        return Condition("not", (parse_condition(node["not"], depth + 1),))
    if node.keys() not in ({"fact", "op"}, {"fact", "op", "value"}):
        raise ValueError("Invalid comparison")
    fact, op = node["fact"], node["op"]
    if type(fact) is not str or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]*", fact):
        raise ValueError("Invalid fact name")
    if type(op) is not str or op not in OPERATORS or ("value" not in node and op != "is_missing"):
        raise ValueError("Invalid operator")
    value = node.get("value")
    if op == "is_missing":
        value = None
    elif op in ("in", "not_in", "contains_any"):
        allowed = (str,) if op == "contains_any" else (str, int, bool, type(None))
        if type(value) is not list or any(type(item) not in allowed for item in value):
            raise ValueError("Invalid comparison list")
        value = tuple(value)
    elif type(value) not in (str, int, bool, type(None)):
        raise ValueError("Invalid comparison value")
    return Condition("leaf", fact=fact, op=op, value=value)


@dataclass(frozen=True)
class RuleBody:
    when: Condition
    decision: BankDecision
    reason: RuleReason
    freeze: bool
    stop: bool


def parse_body(node: object) -> RuleBody:
    if type(node) is not dict or node.keys() != {"when", "then", "stop"}:
        raise ValueError("Invalid compiled rule")
    outcome = node["then"]
    if type(outcome) is not dict or outcome.keys() not in (
        {"decision", "reason"}, {"decision", "reason", "freeze"},
    ):
        raise ValueError("Invalid rule outcome")
    decision, reason, freeze = outcome["decision"], outcome["reason"], outcome.get("freeze", False)
    if (decision not in DECISIONS or reason not in REASONS or type(node["stop"]) is not bool
            or type(freeze) is not bool or (freeze and decision != "DECLINE")):
        raise ValueError("Invalid rule outcome")
    return RuleBody(parse_condition(node["when"]), decision, reason, freeze, node["stop"])
