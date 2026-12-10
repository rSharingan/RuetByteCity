"""Groq credential safety, shared limits and retry behavior without live requests."""

import asyncio
import json
import pickle

import httpx
import pytest

from app.services.groq_client import GroqClient, ProviderFailure, discover_credentials, recovery_delay

KEYS = {f"api_key{i}": f"fake-{i}" for i in (1, 2, 3)}
MESSAGES = [{"role": "user", "content": "Translate rules to JSON."}]


def response(content='{"test":true}'):
    return httpx.Response(200, json={
        "choices": [{"finish_reason": "stop", "message": {"content": content}}],
    })


def test_numeric_key_order_dedup_empty_and_redaction():
    keys = discover_credentials({
        **KEYS, "GROQ_API_KEY_12": "fake-12", "GROQ_API_KEY_4": "fake-4",
        "GROQ_API_KEY_5": " ", "api_key10": "fake-2",
    })
    assert len(discover_credentials(KEYS)) == 3
    assert [key.authorization()["Authorization"] for key in keys] == [
        "Bearer fake-1", "Bearer fake-2", "Bearer fake-3", "Bearer fake-4", "Bearer fake-12",
    ]
    assert "fake-" not in repr(keys)
    with pytest.raises(TypeError, match="cannot be serialized"):
        pickle.dumps(keys[0])


@pytest.mark.parametrize(("status", "category", "code"), [
    (401, "AUTHENTICATION_FAILURE", "invalid_api_key"),
    (403, "PERMISSION_DENIED", "model_permission_blocked_project"),
    (402, "BILLING_RESTRICTION", "billing_error"),
    (400, "INVALID_REQUEST", "invalid_request_error"),
    (404, "MODEL_UNAVAILABLE", "model_not_found"),
    (429, "SHARED_QUOTA_OR_CIRCUIT_BLOCKED", "insufficient_quota"),
])
def test_restrictions_never_rotate_or_log_credentials(status, category, code, caplog):
    async def scenario():
        calls = []

        def transport(request):
            calls.append(request.headers["Authorization"])
            return httpx.Response(status, headers={"retry-after": "30"}, json={
                "error": {"code": code, "message": "fake-1 sensitive response"},
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            provider = GroqClient(http, KEYS)
            with pytest.raises(ProviderFailure) as first:
                await provider.complete(MESSAGES, json.loads, asyncio.get_running_loop().time() + 0.1)
            assert "fake-" not in str(first.value)
            if status in (401, 403, 402, 404, 429):
                with pytest.raises(ProviderFailure, match="AI_PROVIDER_UNAVAILABLE|SHARED_QUOTA_OR_CIRCUIT_BLOCKED"):
                    await provider.complete(MESSAGES, json.loads, asyncio.get_running_loop().time() + 1)
            assert calls == ["Bearer fake-1"]
            if status != 429:
                assert str(first.value) == category
    asyncio.run(scenario())
    assert "fake-" not in caplog.text


def test_same_key_retries_transient_and_invalid_output_under_total_attempt_limit():
    async def scenario():
        calls = []

        def transport(request):
            calls.append(request.headers["Authorization"])
            return {1: httpx.Response(503), 2: response("{")}.get(len(calls), response())

        settings = {**KEYS, "AI_BASE_BACKOFF_MS": "0", "AI_MAX_ATTEMPTS": "3"}
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            provider = GroqClient(http, settings)
            assert await provider.complete(MESSAGES, json.loads, asyncio.get_running_loop().time() + 1) == {"test": True}
            assert calls == ["Bearer fake-1"] * 3
            assert provider.keys[0].requests == 3
    asyncio.run(scenario())


def test_half_open_probes_once_and_reuses_primary_after_recovery():
    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def transport(request):
            calls.append(request.headers["Authorization"])
            entered.set()
            await release.wait()
            return response()

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            provider = GroqClient(http, KEYS)
            loop = asyncio.get_running_loop()
            provider.until = loop.time() - 1
            probe = asyncio.create_task(provider.complete(MESSAGES, json.loads, loop.time() + 1))
            await entered.wait()
            with pytest.raises(ProviderFailure, match="SHARED_QUOTA_OR_CIRCUIT_BLOCKED"):
                await provider.complete(MESSAGES, json.loads, loop.time() + 1)
            release.set()
            await probe
            await provider.complete(MESSAGES, json.loads, loop.time() + 1)
        assert calls == ["Bearer fake-1", "Bearer fake-1"]
    asyncio.run(scenario())


def test_reset_metadata_and_fractional_retry_after():
    assert recovery_delay({
        "retry-after": "0.25", "x-ratelimit-remaining-tokens": "0",
        "x-ratelimit-reset-tokens": "1m2.5s",
    }, 60) == 62.5
    assert recovery_delay({"retry-after": "0.25"}, 60) == 0.25


def test_timeout_stops_at_deadline_and_does_not_rotate():
    async def scenario():
        calls = []

        async def transport(request):
            calls.append(request.headers["Authorization"])
            await asyncio.sleep(1)
            return response()

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            provider = GroqClient(http, KEYS)
            loop = asyncio.get_running_loop()
            with pytest.raises(ProviderFailure, match="NETWORK_TIMEOUT"):
                await provider.complete(MESSAGES, json.loads, loop.time() + 0.03)
        assert calls == ["Bearer fake-1"]
    asyncio.run(scenario())


def test_malformed_provider_output_still_observes_exhausted_shared_quota():
    async def scenario():
        calls = []

        def transport(request):
            calls.append(request.headers["Authorization"])
            bad = response("{")
            bad.headers.update({"x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "30s"})
            return bad

        settings = {**KEYS, "AI_BASE_BACKOFF_MS": "0", "AI_MAX_ATTEMPTS": "3"}
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            provider = GroqClient(http, settings)
            loop = asyncio.get_running_loop()
            with pytest.raises(ProviderFailure, match="INVALID_MODEL_OUTPUT"):
                await provider.complete(MESSAGES, json.loads, loop.time() + 1)
            with pytest.raises(ProviderFailure, match="SHARED_QUOTA_OR_CIRCUIT_BLOCKED"):
                await provider.complete(MESSAGES, json.loads, loop.time() + 1)
            assert calls == ["Bearer fake-1"]
    asyncio.run(scenario())
