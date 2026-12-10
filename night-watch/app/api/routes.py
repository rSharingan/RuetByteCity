"""Night Watch HTTP endpoints and official JSON validation errors."""

import asyncio
import json
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Request, Response

from app.models.response import ApiError, DecisionResponse, HttpReply
from app.services.sequence_manager import REQUEST_BUDGET_SECONDS

router = APIRouter()


def invalid_number(value: str) -> None:
    raise ValueError(f"Invalid JSON number: {value}")


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post(
    "/decide",
    response_model=DecisionResponse,
    responses={
        400: {"description": "Malformed or invalid event"},
        409: {"description": "Payload mismatch or stale sequence"},
        422: {"description": "Ruleset compilation failed"},
    },
)
async def decide(request: Request) -> Response:
    arrived_at = asyncio.get_running_loop().time()
    try:
        async with asyncio.timeout_at(arrived_at + REQUEST_BUDGET_SECONDS):
            body = await request.body()
        payload = json.loads(body, parse_constant=invalid_number, parse_float=Decimal)
    except (TimeoutError, UnicodeError, ValueError, InvalidOperation, RecursionError):
        reply = HttpReply.error("MALFORMED_JSON")
    else:
        if not isinstance(payload, dict):
            reply = HttpReply.error("MALFORMED_JSON")
        else:
            try:
                reply = await request.app.state.processor.process(payload, arrived_at)
            except ApiError as exc:
                reply = HttpReply.error(exc.code)
            except RecursionError:
                reply = HttpReply.error("MALFORMED_JSON")
    return Response(content=reply.body, status_code=reply.status, media_type="application/json")
