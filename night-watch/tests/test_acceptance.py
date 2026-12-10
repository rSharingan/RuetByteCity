"""Exercise HTTP sequencing, reconciliation and the shared eight-second budget."""

import asyncio
from statistics import median
from time import perf_counter

import httpx
import pytest

from app.main import create_app
from app.services.groq_client import GroqClient
from app.services.rule_compiler import HybridRuleCompiler
from app.services.rule_engine import DefaultRules
from tests import event, ruleset, start


def test_thirty_concurrent_requests_preserve_ledger_and_hourly_capacity():
    async def scenario():
        app = create_app()
        sessions = ("RUSH-1", "RUSH-2", "RUSH-3")
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
                for session in sessions:
                    payload = start(session, gap=1500, opening=100000, rules=ruleset("HOLD"))
                    assert (await client.post("/decide", json=payload)).status_code == 200

                async def submit(session, seq):
                    began = perf_counter()
                    payload = event("MFS_CASHOUT", seq, session, amount=10000)
                    result = await client.post("/decide", json=payload)
                    return result, perf_counter() - began

                outcomes = await asyncio.gather(*(
                    submit(session, seq) for seq in range(11, 1, -1) for session in sessions
                ))
                measurements = sorted(elapsed for _, elapsed in outcomes)
                slowest = measurements[-1]
                assert slowest < 8
                print(
                    f"30-request reversed wave: min {measurements[0] * 1000:.2f} ms, "
                    f"median {median(measurements) * 1000:.2f} ms, "
                    f"P95 {measurements[28] * 1000:.2f} ms, max {slowest * 1000:.2f} ms"
                )
                for session_index, session in enumerate(sessions):
                    replies = outcomes[session_index::len(sessions)]
                    for seq, (reply, _) in zip(range(11, 1, -1), replies):
                        assert reply.status_code == 200
                        body = reply.json()
                        assert body["decision"] == ("HOLD" if seq <= 6 else "APPROVE")
                        assert body["reason_codes"] == (["NONE"] if seq <= 6 else ["HOLD_CAPACITY_EXCEEDED"])
                        assert body["balance_after"] == 100000 - 10000 * (seq - 1)
                    state = app.state.processor.sessions[session]
                    assert list(state.history) == list(range(1, 12))
                    assert state.ledger.external_credits == 0
                    assert state.ledger.finalized_external_debits == 50000
                    assert state.accounts["A-1"].posted_balance == state.accounts["A-1"].reserved_balance == 50000
                    assert sum(state.ledger.hourly_holds.values()) == len(state.ledger.holds) == 5
                    state.ledger.verify()

    asyncio.run(scenario())


@pytest.mark.parametrize("gap_ms", [1500])
def test_missing_sequence_and_slow_compilation_share_one_http_deadline(gap_ms):
    async def scenario():
        provider_started = None
        cancelled = False
        calls = 0

        async def slow_provider(request):
            nonlocal calls, cancelled, provider_started
            calls += 1
            provider_started = perf_counter()
            try:
                await asyncio.sleep(12)
            finally:
                cancelled = True

        async with httpx.AsyncClient(transport=httpx.MockTransport(slow_provider)) as transport:
            provider = GroqClient(transport, {
                "GROQ_API_KEY": "deadline-test-key",
                "AI_REQUEST_BUDGET_MS": "7500",
                "AI_MAX_ATTEMPTS": "1",
            })
            app = create_app(compiler=HybridRuleCompiler(provider))
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
                    async def submit(payload):
                        return await client.post("/decide", json=payload)

                    assert (await submit(start(gap=gap_ms, rules=ruleset("DECLINE")))).status_code == 200
                    payload = event("RULES_UPDATE", 3, rules=ruleset("HOLD", enabled=True))
                    began = perf_counter()
                    result = await submit(payload)
                    elapsed = perf_counter() - began
                    assert (result.status_code, result.json()) == (422, {"error": "COMPILATION_FAILED"})
                    assert provider_started is not None and provider_started - began >= 1.4
                    assert elapsed < 7
                    print(f"Gap plus canceled provider maximum latency: {elapsed * 1000:.2f} ms")
                    duplicate = await submit(payload)
                    assert duplicate.status_code == 422 and duplicate.content == result.content
                    assert calls == 1 and cancelled
                    subsequent = await submit(event("TRANSFER", 4))
                    assert subsequent.json()["decision"] == "DECLINE"
                    state = app.state.processor.sessions["S-1"]
                    assert state.balances["A-1"] == 1000 and not state.ledger.holds
                    assert list(state.history) == [1, 3, 4]
                    state.ledger.verify()

    asyncio.run(scenario())


def test_compiler_that_returns_after_cancellation_cannot_activate(monkeypatch):
    monkeypatch.setattr("app.services.event_processor.REQUEST_BUDGET_SECONDS", 0.15)

    async def scenario():
        cancelled = asyncio.Event()
        release = asyncio.Event()
        returned = asyncio.Event()

        class LateCompiler:
            async def compile_async(self, rules, deadline):
                if rules.version == "late":
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        cancelled.set()
                        await release.wait()
                    returned.set()
                return DefaultRules(rules.default)

        app = create_app(compiler=LateCompiler())
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
                async def submit(payload):
                    return await client.post("/decide", json=payload)

                assert (await submit(start(rules=ruleset("DECLINE")))).status_code == 200
                pending = event("RULES_UPDATE", 2, rules=dict(ruleset("HOLD"), version="late"))
                try:
                    response = await asyncio.wait_for(submit(pending), timeout=1)
                    assert (response.status_code, response.json()) == (422, {"error": "COMPILATION_FAILED"})
                    await asyncio.wait_for(cancelled.wait(), timeout=1)
                    assert not returned.is_set()
                finally:
                    release.set()
                await asyncio.wait_for(returned.wait(), timeout=1)
                duplicate = await submit(pending)
                assert (duplicate.status_code, duplicate.content) == (422, response.content)
                assert (await submit(event("TRANSFER", 3))).json()["decision"] == "DECLINE"
                state = app.state.processor.sessions["S-1"]
                assert state.balances == {"A-1": 1000, "A-2": 200} and not state.ledger.holds

    asyncio.run(scenario())


def test_incomplete_request_body_times_out_without_opening_a_session(monkeypatch):
    monkeypatch.setattr("app.api.routes.REQUEST_BUDGET_SECONDS", 0.05)

    async def incomplete_body():
        yield b'{"type":"SESSION_START",'
        await asyncio.sleep(2)

    async def scenario():
        app = create_app()
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
                response = await asyncio.wait_for(
                    client.post("/decide", content=incomplete_body()), timeout=1
                )
                assert (response.status_code, response.json()) == (400, {"error": "MALFORMED_JSON"})
                assert not app.state.processor.sessions

    asyncio.run(scenario())
