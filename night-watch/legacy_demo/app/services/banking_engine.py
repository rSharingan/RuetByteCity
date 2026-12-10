"""Prepare the simulated banking action for a decision."""

from collections.abc import Callable

from legacy_demo.app.models.response import Decision
from legacy_demo.app.services.hold_manager import Hold, create_hold


def prepare_hold(decision: Decision, clock: Callable[[], float]) -> Hold | None:
    if decision == "hold":
        return create_hold(clock())
    return None
