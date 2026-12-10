"""Check out-of-order delivery and duplicate joining with deterministic barriers."""

import asyncio
import json
from threading import Event as ThreadEvent

import pytest

from app.models.response import ApiError
from app.services.event_processor import EventProcessor
from app.services.rule_compiler import DefaultOnlyCompiler
from tests import event, ruleset, start


async def submit(processor, payload):
    return await processor.process(payload, asyncio.get_running_loop().time())


async def wait_for_pending(session, seq):
    async with session.changed:
        await asyncio.wait_for(session.changed.wait_for(lambda: seq in session.pending), 2)


def test_out_of_order_wait_leaves_other_sessions_free():
    async def scenario():
        processor = EventProcessor()
        await submit(processor, start(gap=6000))
        await submit(processor, start("S-2"))
        state = processor.sessions["S-1"]

        seq4 = asyncio.create_task(submit(processor, event("LOGIN", 4)))
        await wait_for_pending(state, 4)
        assert not seq4.done()
        assert (await submit(processor, event("LOGIN", session="S-2"))).status == 200
        assert not seq4.done()

        # The earlier event has a later network receipt timestamp.
        seq3 = event("LOGIN", 3, received_at="2026-12-10T22:30:40+06:00")
        assert (await submit(processor, event("LOGIN", 2))).status == 200
        assert (await submit(processor, seq3)).status == 200
        assert (await seq4).status == 200
        assert tuple(state.history) == (1, 2, 3, 4)

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


def test_buffered_event_timestamp_must_follow_the_committed_predecessor():
    async def scenario():
        processor = EventProcessor()
        await submit(processor, start(gap=6000))
        state = processor.sessions["S-1"]
        earlier = event("LOGIN", 2)
        regressing = event("TRANSFER", 3, ts=earlier["ts"])
        pending = asyncio.create_task(submit(processor, regressing))
        await wait_for_pending(state, 3)
        assert (await submit(processor, earlier)).status == 200
        rejection = await pending
        assert (rejection.status, json.loads(rejection.body)) == (400, {"error": "INVALID_FIELD"})
        assert state.balances["A-1"] == 1000 and state.expected_seq == 3
        assert (await submit(processor, event("TRANSFER", 3))).status == 200
        assert state.balances["A-1"] == 880

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


class BlockingCompiler(DefaultOnlyCompiler):
    def __init__(self):
        self.entered = ThreadEvent()
        self.release = ThreadEvent()
        self.updates = 0

    def compile(self, rules):
        if rules.version == "R-BLOCK":
            self.updates += 1
            self.entered.set()
            if not self.release.wait(3):
                raise RuntimeError("Test did not release compiler")
        return super().compile(rules)


def test_concurrent_identical_requests_join_in_flight_compilation():
    async def scenario():
        compiler = BlockingCompiler()
        processor = EventProcessor(compiler)
        await submit(processor, start())
        await submit(processor, start("S-2"))
        payload = event("RULES_UPDATE", rules=dict(ruleset(), version="R-BLOCK"))
        original = asyncio.create_task(submit(processor, payload))
        try:
            assert await asyncio.to_thread(compiler.entered.wait, 1)
            duplicates = [asyncio.create_task(submit(processor, payload)) for _ in range(30)]
            assert (await submit(processor, event("LOGIN", session="S-2"))).status == 200
            assert all(not duplicate.done() for duplicate in duplicates)
        finally:
            compiler.release.set()
        replies = await asyncio.gather(original, *duplicates)
        assert all(reply is replies[0] for reply in replies)
        assert replies[0].status == 200
        assert compiler.updates == 1
        assert tuple(processor.sessions["S-1"].history) == (1, 2)

    asyncio.run(asyncio.wait_for(scenario(), timeout=4))


@pytest.mark.parametrize("decision", ["APPROVE", "HOLD"])
def test_vector_g_only_earlier_outgoing_can_spend_available_funds(decision):
    async def scenario():
        processor = EventProcessor()
        await submit(processor, start(opening=100000, rules=ruleset(decision), gap=6000))
        state = processor.sessions["S-1"]
        later = asyncio.create_task(submit(processor, event("MFS_CASHOUT", 3, amount=60000)))
        await wait_for_pending(state, 3)
        earlier = await submit(processor, event("MFS_CASHOUT", 2, amount=60000))
        assert json.loads(earlier.body)["decision"] == decision
        assert json.loads((await later).body)["reason_codes"] == ["INSUFFICIENT_FUNDS"]
        assert state.balances["A-1"] == 40000
        state.ledger.verify()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


def test_vector_i_twenty_duplicate_holds_and_racing_verdicts():
    async def scenario():
        processor = EventProcessor()
        await submit(processor, start(opening=100000, rules=ruleset("HOLD"), gap=6000))
        state = processor.sessions["S-1"]
        request = event("TRANSFER", 3, amount=25000)
        duplicates = [asyncio.create_task(submit(processor, request)) for _ in range(20)]
        await wait_for_pending(state, 3)
        with pytest.raises(ApiError, match="PAYLOAD_MISMATCH"):
            await submit(processor, dict(request, amount=20000))

        legit = asyncio.create_task(submit(
            processor, event("ANALYST_VERDICT", 5, ref_seq=3, verdict="LEGIT")
        ))
        fraud = asyncio.create_task(submit(
            processor, event("ANALYST_VERDICT", 4, ref_seq=3, verdict="FRAUD")
        ))
        await wait_for_pending(state, 4)
        assert (await submit(processor, event("LOGIN", 2))).status == 200
        replies = await asyncio.gather(*duplicates)
        assert all(reply is replies[0] for reply in replies)
        assert json.loads(replies[0].body)["balance_after"] == 75000
        assert (await fraud).status == (await legit).status == 200
        assert state.balances == {"A-1": 100000, "A-2": 200}
        assert tuple(state.ledger.holds) == (3,)
        assert dict(state.ledger.hourly_holds) == {"2026-12-10T22": 1}
        assert state.ledger.holds[3].status == "RELEASED"
        assert state.ledger.holds[3].resolution_seq == 4
        assert await submit(processor, request) is replies[0]
        state.ledger.verify()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))
