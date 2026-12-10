"""Represent simulated holds and their expiry."""

from dataclasses import dataclass

HOLD_SECONDS = 5 * 60


@dataclass(frozen=True)
class Hold:
    expires_at: float

    def is_active(self, now: float) -> bool:
        return now < self.expires_at


def create_hold(now: float) -> Hold:
    return Hold(expires_at=now + HOLD_SECONDS)
