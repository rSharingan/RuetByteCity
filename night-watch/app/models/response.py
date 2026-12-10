"""Define the decision returned by the API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

Decision = Literal["allow", "hold", "block"]


class DecisionResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    decision: Decision
