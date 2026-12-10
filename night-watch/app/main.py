"""Create the existing Night Watch FastAPI service."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI

from app.api.routes import router
from app.services.banking_engine import BankingEngine
from app.services.event_processor import EventProcessor
from app.services.groq_client import GroqClient, local_config
from app.services.rule_compiler import AsyncRuleCompiler, HybridRuleCompiler, RuleCompiler


def create_app(
    *, compiler: RuleCompiler | AsyncRuleCompiler | None = None, banking: BankingEngine | None = None
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if compiler is not None:
            application.state.processor = EventProcessor(compiler, banking)
            yield
        else:
            config = local_config(Path(__file__).resolve().parents[1] / ".env")
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as http:
                provider = GroqClient(http, config)
                del config
                application.state.processor = EventProcessor(HybridRuleCompiler(provider), banking)
                yield

    application = FastAPI(title="Night Watch", lifespan=lifespan)
    application.include_router(router)
    return application


app = create_app()
