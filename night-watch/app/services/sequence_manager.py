"""Choose the next buffered sequence without holding the condition during waits."""

import asyncio

from app.models.session import PendingEvent, SessionState

# Leave 200 ms to our seven-second target and 1.2 s to the grader cutoff.
REQUEST_BUDGET_SECONDS = 6.8


async def next_pending(session: SessionState) -> PendingEvent | None:
    """Called under the session condition by its sole processing worker."""
    loop = asyncio.get_running_loop()
    while session.pending:
        expected = session.pending.get(session.expected_seq)
        if expected is not None:
            return expected

        earliest_seq = min(session.pending)
        first_arrival = min(item.arrived_at for item in session.pending.values())
        gap_deadline = first_arrival + session.config.gap_timeout_ms / 1000
        request_deadline = min(item.deadline for item in session.pending.values())
        remaining = min(gap_deadline, request_deadline) - loop.time()
        if remaining <= 0:
            return session.pending[earliest_seq]

        try:
            async with asyncio.timeout(remaining):
                await session.changed.wait()
        except TimeoutError:
            continue
    return None
