"""Create the FastAPI application and initialize its decision processor."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from legacy_demo.app.api.routes import router
from legacy_demo.app.services.event_processor import EventProcessor
from legacy_demo.app.services.rule_compiler import compile_rules
from legacy_demo.app.services.rule_parser import parse_rules

DEMO_RULES = (
    {
        "id": "rapid-outgoing-transactions",
        "priority": 10,
        "enabled": True,
        "when": {"fact": "f.out_count_10m", "op": "gte", "value": 3},
        "then": {
            "decision": "HOLD",
            "reason": "ACCOUNT_TAKEOVER",
            "freeze": False,
            "stop": False,
        },
    },
    {
        "id": "block-large-amount",
        "priority": 20,
        "minimum_amount": 5_000_000,
        "decision": "block",
        "reason": "AMOUNT_THRESHOLD",
    },
    {
        "id": "hold-large-amount",
        "priority": 30,
        "minimum_amount": 1_000_000,
        "decision": "hold",
        "reason": "AMOUNT_THRESHOLD",
    },
)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    rules = compile_rules(parse_rules(DEMO_RULES))
    application.state.processor = EventProcessor(rules)
    yield


app = FastAPI(title="Night Watch", lifespan=lifespan)
app.include_router(router)
