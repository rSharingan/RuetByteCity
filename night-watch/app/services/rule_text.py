"""Deterministic parser for recognized desk phrases and shared semantic checks."""

import re
from collections import Counter

from app.services.rule_ast import RuleBody, parse_body

REASON_WORDS = {
    "with no fraud reason": "NONE",
    "as an account takeover": "ACCOUNT_TAKEOVER",
    "as mule activity": "MULE_ACTIVITY",
    "as a social engineering scam": "SOCIAL_ENGINEERING_SCAM",
    "as card testing": "CARD_TESTING",
    "as a dormant reactivation": "DORMANT_REACTIVATION",
}
OUTCOME = re.compile(
    r"\b(approve|hold|decline) it(?: for the analysts)? (" + "|".join(REASON_WORDS) + r")\b",
    re.IGNORECASE,
)
CONTROL = re.compile(
    r"(?:(?:once|if) that matches,?\s*)?(?:and\s+)?"
    r"(don['’]t check any further rules|keep checking the rest)", re.IGNORECASE,
)
FREEZE = re.compile(r"\b(?:and )?freeze the account\b", re.IGNORECASE)
QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')
INTEGER = r"-?(?:0|[1-9][0-9]*)"
OUTGOING = (
    r"outgoing payments? \((?:a )?transfers?, mfs cash-outs?, card payments?"
    r"(?:,? or| and) bill payments?\)"
)
ACCOUNT_TAIL = r"(?: from (?:the same|this) account)?"
LIMIT = {"at least": "gte", "more than": "gt", "no more than": "lte", "less than": "lt"}


def mask_literals(text):
    # Keep offsets and prevent delimiter whitespace from swallowing a quoted value.
    return QUOTED.sub(lambda match: "\0" * len(match[0]), text)


def outcome_parts(text):
    masked = mask_literals(text)
    outcome = list(OUTCOME.finditer(masked))
    controls = list(CONTROL.finditer(masked))
    if len(outcome) != 1 or len(controls) != 1:
        raise ValueError("Unsupported outcome phrasing")
    match, control = outcome[0], controls[0]
    return match, control, {
        "decision": match[1].upper(), "reason": REASON_WORDS[match[2].lower()],
        "freeze": FREEZE.search(masked) is not None,
    }, control[1].lower().startswith("don")


def leaf(fact, op, value):
    return {"fact": fact, "op": op, "value": value}


def top_level_mask(text):
    masked = list(mask_literals(text))
    depth = 0
    for index, char in enumerate(masked):
        if char == "(":
            depth += 1
        if depth:
            masked[index] = " "
        if char == ")":
            depth -= 1
    return "".join(masked)


def split_conditions(text, pattern):
    pieces = []
    start = 0
    for match in re.finditer(pattern, top_level_mask(text), re.IGNORECASE):
        pieces.append(text[start:match.start()].strip(" ,"))
        start = match.end()
    pieces.append(text[start:].strip(" ,"))
    return pieces


def clean_condition(text):
    return re.sub(
        r"^(?:(?:if|when|provided that|on top of both of those|also)\s+|"
        r"(?:three things come together|all of these|three things):\s*)+",
        "", text.strip(" ,.;"), flags=re.IGNORECASE,
    )


def parse_clause(text, depth=1):
    if depth > 5:
        raise ValueError("Condition nesting exceeds five levels")
    text = clean_condition(text)
    lowered = text.lower()
    if lowered in ("all of an empty list of conditions are met, which is always true",
                   "all of an empty list of conditions are met"):
        return {"all": []}
    if lowered in ("any of an empty list of conditions are met, which is never true",
                   "any of an empty list of conditions are met"):
        return {"any": []}
    prefix = "it is not the case that "
    if lowered.startswith(prefix):
        return {"not": parse_clause(text[len(prefix):], depth + 1)}

    # Relative thresholds and “missing or null” are indivisible.
    if lowered.startswith(("either ", "any one of these:")):
        start = 7 if lowered.startswith("either ") else len("any one of these:")
        parts = split_conditions(text[start:], r"\s+or\s+(?!(?:less|more|null)\b)|,\s*(?:or\s+)?")
        if len(parts) >= 2:
            return {"any": [parse_clause(part, depth + 1) for part in parts]}
        raise ValueError("Incomplete any group")
    if lowered.startswith("both "):
        parts = split_conditions(text[5:], r"\s+and\s+")
        if len(parts) < 2:
            raise ValueError("Incomplete all group")
        return {"all": [parse_clause(part, depth + 1) for part in parts]}

    try:
        return parse_atom(text)
    except ValueError:
        pass

    parts = split_conditions(text, r",\s*(?:and\s+)?")
    if len(parts) == 1 and not re.search(r"\beither\b", top_level_mask(text), re.IGNORECASE):
        parts = split_conditions(text, r"\s+and\s+")
    if len(parts) >= 2:
        return {"all": [parse_clause(part, depth + 1) for part in parts]}
    raise ValueError("Unsupported condition phrasing")


def parse_atom(text):
    lowered = text.lower()
    match = re.fullmatch(
        rf"(?:the customer['’]s (?:(?:latest|most recent) )?sim (?:was swapped|swap was)|"
        rf"the customer(?:['’]s sim)? (?:had a sim swap|was swapped)|(?:their|the) sim was swapped) "
        rf"({INTEGER}) minutes ago or less", lowered,
    )
    if match:
        return leaf("f.mins_since_sim_swap", "lte", int(match[1]))
    if re.fullmatch(
        r"(?:it['’]s|it is|this is) a transfer to a payee "
        r"(?:they have|they['’]ve|this customer has|the customer has) never paid before", lowered,
    ):
        return leaf("counterparty.is_new", "eq", True)
    match = re.fullmatch(
        rf"(?:the|this) customer (?:has )?failed to log in ({INTEGER}) or more times "
        rf"in the ({INTEGER}) minutes before this (?:event|one)", lowered,
    )
    if match and int(match[2]) in (20, 30, 45, 60):
        return leaf(f"f.failed_logins_{match[2]}m", "gte", int(match[1]))
    match = re.fullmatch(
        rf"(?:the|this) account (?:has )?already (?:sent|made) "
        rf"(?:(at least) ({INTEGER})|({INTEGER}) or more) {OUTGOING}{ACCOUNT_TAIL} "
        rf"in the ({INTEGER}) minutes before this (?:one|event)", lowered,
    )
    if match and int(match[4]) in (10, 15, 20, 25, 30):
        return leaf(f"f.out_count_{match[4]}m", "gte", int(match[2] or match[3]))

    numeric_facts = {
        "amount": "event.amount", "transaction amount": "event.amount",
        "available balance": "account.balance", "account balance": "account.balance",
        "dhaka clock hour": "txn.hour", "hour in dhaka": "txn.hour",
    }
    for label, fact in numeric_facts.items():
        match = re.fullmatch(
            rf"(?:the )?{label} is (?:(at least|more than|no more than|less than) ({INTEGER})"
            rf"(?: taka)?|({INTEGER})(?: taka)? or (more|less))", lowered,
        )
        if match:
            op = LIMIT[match[1]] if match[1] else {"more": "gte", "less": "lte"}[match[4]]
            return leaf(fact, op, int(match[2] or match[3]))

    text_facts = {
        "memo": "event.memo", "customer segment": "event.customer.segment",
        "merchant category": "event.merchant.category", "biller category": "event.biller_category",
        "transfer rail": "event.rail", "event type": "event.type", "home geo": "event.customer.home_geo",
    }
    for label, fact in text_facts.items():
        match = re.fullmatch(
            rf'(?:the )?{label} (is not equal to|is equal to|equals) ("(?:[^"\\]|\\.)*")',
            text, re.IGNORECASE,
        )
        if match:
            return leaf(fact, "neq" if match[1].lower().startswith("is not") else "eq", match[2][1:-1])
        if re.fullmatch(rf"(?:the )?{label} is missing or null", lowered):
            return leaf(fact, "is_missing", None)
        match = re.fullmatch(
            rf"(?:the )?{label} (contains any of these, ignoring case|is one of(?: these)?|"
            rf"is none of(?: these)?):\s*(.+)", text, re.IGNORECASE,
        )
        if match:
            # Desk text already passed through JSON decoding at the API boundary.
            quoted = QUOTED.pattern
            if not re.fullmatch(rf"{quoted}(?:\s*,\s*{quoted})*", match[2]):
                raise ValueError("Unsupported local list literal")
            items = [token[0][1:-1] for token in QUOTED.finditer(match[2])]
            phrase = match[1].lower()
            op = "contains_any" if phrase.startswith("contains") else "not_in" if phrase.startswith("is none") else "in"
            return leaf(fact, op, items)
    if re.fullmatch(r"(?:the )?transfer payee (?:is|has been) confirmed (?:as )?fraudulent", lowered):
        return leaf("counterparty.confirmed_fraud", "eq", True)
    raise ValueError("Unsupported condition phrasing")


def compile_text(text: str) -> RuleBody:
    match, control, outcome, stop = outcome_parts(text)
    masked = mask_literals(text)
    if re.match(r"\s*(?:if|when|provided that)\b", masked, re.IGNORECASE):
        condition = re.sub(r",?\s*then\s*$", "", text[:match.start()], flags=re.IGNORECASE)
        suffix = masked[match.end():]
        suffix = FREEZE.sub("", CONTROL.sub("", suffix)).strip(" .,;")
        if suffix:
            raise ValueError("Unsupported outcome suffix")
    else:
        prefix = masked[:match.start()].strip()
        gap = masked[match.end():control.start()]
        conditional = re.match(
            r"\s*[,.;]?\s*(?:(?:and )?freeze the account\b\s*[,.;]?\s*)?"
            r"(?:when|if|provided that)\s+", gap, re.IGNORECASE,
        )
        if prefix or not conditional or masked[control.end():].strip(" .;,"):
            raise ValueError("Unsupported outcome-first phrasing")
        condition = text[match.end() + conditional.end():control.start()]
    return parse_body({"when": parse_clause(condition), "then": outcome, "stop": stop})


def check_translation(text: str, body: RuleBody) -> None:
    """Check independently recognizable outcome and explicitly quoted/numeric literals."""
    try:
        _, _, outcome, stop = outcome_parts(text)
    except ValueError:
        outcome = None
    if outcome and (body.decision, body.reason, body.freeze, body.stop) != (
        outcome["decision"], outcome["reason"], outcome["freeze"], stop
    ):
        raise ValueError("Compiled outcome differs from the source text")

    source_strings = Counter(match[0][1:-1] for match in QUOTED.finditer(text))
    values = []
    age_numbers = set()
    stack = [body.when]
    while stack:
        condition = stack.pop()
        stack.extend(condition.children)
        if condition.kind == "leaf":
            literals = condition.value if isinstance(condition.value, tuple) else (condition.value,)
            values.extend(literals)
            if condition.fact == "event.customer.age_band":
                for item in literals:
                    if item in ("18-25", "26-35", "36-45", "46-59", "60+"):
                        age_numbers.update(map(int, re.findall(r"\d+", item)))
    if source_strings - Counter(value for value in values if type(value) is str):
        raise ValueError("Quoted literals were changed or omitted")
    source_numbers = set(map(int, re.findall(r"(?<![\w.])(-?\d+)(?![\w.])", mask_literals(text))))
    numeric_literals = {value for value in values if type(value) is int}
    known_numbers = numeric_literals | age_numbers
    for keyword in body.when.keywords:
        known_numbers.update(map(int, re.findall(r"\d+", keyword)))
    if source_numbers - known_numbers or numeric_literals - source_numbers:
        raise ValueError("Numeric literals were changed, added or omitted")
