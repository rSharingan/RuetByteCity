"""Define the health and decision endpoints."""

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from legacy_demo.app.models.event import Event
from legacy_demo.app.models.response import DecisionResponse
from legacy_demo.app.models.session import RulesUpdate, SessionStart
from legacy_demo.app.services.event_processor import SequenceConflict
from legacy_demo.app.services.history_manager import EventConflict
from legacy_demo.app.services.session_manager import SessionConflict

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post(
    "/decide",
    response_model=None,
    responses={409: {"description": "Event ID or session ownership conflict"}},
)
def decide(payload: dict[str, object], request: Request) -> DecisionResponse | JSONResponse:
    try:
        event_type = payload.get("type")
        if event_type == "SESSION_START":
            result = request.app.state.processor.process_session_start(
                SessionStart.model_validate(payload)
            )
            return JSONResponse(status_code=result.status_code, content=result.body)
        if event_type == "RULES_UPDATE":
            result = request.app.state.processor.process_rules_update(
                RulesUpdate.model_validate(payload)
            )
            return JSONResponse(status_code=result.status_code, content=result.body)

        event = Event.model_validate(payload)
        return request.app.state.processor.process(event)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(include_context=False),
        ) from exc
    except (EventConflict, SessionConflict, SequenceConflict) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
