"""Define the health and decision endpoints."""

from fastapi import APIRouter, HTTPException, Request, status

from app.models.event import Event
from app.models.response import DecisionResponse
from app.services.history_manager import EventConflict
from app.services.session_manager import SessionConflict

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post(
    "/decide",
    response_model=DecisionResponse,
    responses={409: {"description": "Event ID or session ownership conflict"}},
)
def decide(event: Event, request: Request) -> DecisionResponse:
    try:
        return request.app.state.processor.process(event)
    except (EventConflict, SessionConflict) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
