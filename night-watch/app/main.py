"""Create the FastAPI application and initialize its decision processor."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.services.event_processor import EventProcessor
from app.services.rule_compiler import compile_rules
from app.services.rule_parser import parse_rules

DEMO_RULES = (
    {"priority": 1, "minimum_amount": 5_000_000, "decision": "block"},
    {"priority": 2, "minimum_amount": 1_000_000, "decision": "hold"},
)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    rules = compile_rules(parse_rules(DEMO_RULES))
    application.state.processor = EventProcessor(rules)
    yield


app = FastAPI(title="Night Watch", lifespan=lifespan)
app.include_router(router)
