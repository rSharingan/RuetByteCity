"""Night Watch tests and a shared example transaction."""


def transaction(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "event_id": "evt-001",
        "session_id": "session-001",
        "event_type": "transaction",
        "account_id": "account-001",
        "amount_minor": 250_000,
        "currency": "BDT",
    }
    return {**payload, **overrides}
