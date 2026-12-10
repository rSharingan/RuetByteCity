"""Define the health and decision endpoints."""

from fastapi import APIRouter, HTTPException, status

from app.models.event import Event
from app.models.response import DecisionResponse

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post(
    "/decide",
    response_model=DecisionResponse,
    responses={501: {"description": "Decision processing is not implemented"}},
)
def decide(event: Event) -> DecisionResponse:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Decision processing is not implemented yet.",
    )
