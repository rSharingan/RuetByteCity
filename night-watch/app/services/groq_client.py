"""Single Groq transport, credential store and shared quota circuit per process."""

import asyncio
import logging
import math
import os
import random
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, TypeVar

import httpx

logger = logging.getLogger(__name__)
ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
KEY_NAME = re.compile(r"(?:GROQ_API_KEY_?|api_key_?)([0-9]+)", re.IGNORECASE)
T = TypeVar("T")


class ProviderFailure(ValueError):
    """Contains a sanitized category only."""


class Credential:
    __slots__ = ("index", "_secret", "requests", "successes", "failures", "last_used", "last_error")

    def __init__(self, index, secret):
        self.index = index
        self._secret = secret
        self.requests = self.successes = self.failures = 0
        self.last_used = None
        self.last_error = None

    def __repr__(self):
        return f"Credential(index={self.index})"

    def __reduce_ex__(self, protocol):
        raise TypeError("Credentials cannot be serialized")

    def authorization(self):
        return {"Authorization": f"Bearer {self._secret}"}


def local_config(path: Path) -> dict[str, str]:
    """Read the project's simple KEY=VALUE configuration without altering the environment."""
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.removeprefix("export ").partition("=")
            if sep and name.strip() and not name.lstrip().startswith("#"):
                value = value.strip()
                if value[:1] in ("'", '"') and value.endswith(value[0]):
                    value = value[1:-1]
                values[name.strip()] = value
    return {**values, **os.environ}


def discover_credentials(config):
    candidates = []
    for name, value in config.items():
        match = KEY_NAME.fullmatch(name)
        if match:
            candidates.append((int(match[1]), name, value.strip()))
        elif name == "GROQ_API_KEY":
            candidates.append((0, name, value.strip()))
    seen = set()
    credentials = []
    for _, _, value in sorted(candidates, key=lambda item: item[:2]):
        if value and value not in seen:
            credentials.append(Credential(len(credentials) + 1, value))
            seen.add(value)
    return tuple(credentials)


def classify(response):
    try:
        error = response.json().get("error", {})
        code = error.get("code")
        kind = error.get("type")
        codes = (code, kind)
    except (ValueError, AttributeError):
        codes = ()
    status = response.status_code
    if status in (401, 403) and "invalid_api_key" in codes:
        return "AUTHENTICATION_FAILURE"
    if status == 402 or any(code in codes for code in ("billing_error", "spend_limit_exceeded")):
        return "BILLING_RESTRICTION"
    if status == 429:
        if "insufficient_quota" in codes or response.headers.get("x-ratelimit-remaining-requests") == "0":
            return "SHARED_QUOTA_EXHAUSTED"
        return "TEMPORARY_RATE_LIMIT"
    if status == 401:
        return "AUTHENTICATION_FAILURE"
    if status == 403:
        return "PERMISSION_DENIED"
    if status == 404 or "model_not_found" in codes or "model_decommissioned" in codes:
        return "MODEL_UNAVAILABLE"
    if status == 498 or "capacity_exceeded" in codes:
        return "PROVIDER_OVERLOAD"
    if status == 408:
        return "NETWORK_TIMEOUT"
    if status >= 500:
        return "TRANSIENT_SERVER_ERROR"
    if status == 422 or "json_validate_failed" in codes:
        return "INVALID_MODEL_OUTPUT"
    if status in (400, 413):
        return "INVALID_REQUEST"
    return "UNKNOWN_ERROR"


def recovery_delay(headers, default):
    delays = []
    retry = headers.get("retry-after")
    if retry:
        try:
            delays.append(max(0.0, float(retry)))
        except ValueError:
            try:
                delays.append(max(0.0, (parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds()))
            except (ValueError, TypeError, OverflowError):
                pass
    for name in ("requests", "tokens"):
        if headers.get(f"x-ratelimit-remaining-{name}") != "0":
            continue
        reset = headers.get(f"x-ratelimit-reset-{name}", "")
        pieces = re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", reset)
        if pieces and "".join(number + unit for number, unit in pieces) == reset:
            scale = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
            delays.append(sum(float(number) * scale[unit] for number, unit in pieces))
    return max((delay for delay in delays if math.isfinite(delay)), default=default)


class GroqClient:
    def __init__(self, http: httpx.AsyncClient, config):
        self.http = http
        self.keys = discover_credentials(config)
        self.model = config.get("GROQ_MODEL", "qwen/qwen3.8-27b")
        self.attempts = min(5, max(1, int(config.get("AI_MAX_ATTEMPTS", "3"))))
        self.budget = min(7.5, max(0.1, int(config.get("AI_REQUEST_BUDGET_MS", "4000")) / 1000))
        self.cooldown = max(1, int(config.get("AI_DEFAULT_COOLDOWN_SECONDS", "60")))
        self.threshold = max(1, int(config.get("AI_CIRCUIT_FAILURE_THRESHOLD", "3")))
        self.recovery = max(1, int(config.get("AI_CIRCUIT_RECOVERY_SECONDS", "5")))
        self.base = max(0, int(config.get("AI_BASE_BACKOFF_MS", "200")) / 1000)
        self.max_backoff = max(self.base, int(config.get("AI_MAX_BACKOFF_MS", "1000")) / 1000)
        self.slots = asyncio.Semaphore(2)
        self.lock = asyncio.Lock()
        self.until = 0.0
        self.probe = False
        self.blocked = False
        self.failures = 0

    async def _lease(self, now):
        async with self.lock:
            if self.blocked or not self.keys:
                raise ProviderFailure("AI_PROVIDER_UNAVAILABLE")
            if self.until > now or self.probe:
                raise ProviderFailure("SHARED_QUOTA_OR_CIRCUIT_BLOCKED")
            probe = self.until != 0
            self.probe = probe
            # Groq has organization-wide quotas and narrower project restrictions.
            # No documented credential-specific recovery authorizes rotation here.
            key = self.keys[0]
            key.requests += 1
            key.last_used = now
            return key, probe

    async def _record(self, key, probe, category, now, delay):
        async with self.lock:
            if probe:
                self.probe = False
            key.last_error = category
            if category is None:
                key.successes += 1
                if delay:
                    self.until = max(self.until, now + delay)
                elif probe or self.until == 0:
                    self.until = 0.0
                    self.failures = 0
                return
            key.failures += 1
            if category in {"AUTHENTICATION_FAILURE", "PERMISSION_DENIED", "BILLING_RESTRICTION", "MODEL_UNAVAILABLE"}:
                self.blocked = True
            elif category in {"SHARED_QUOTA_EXHAUSTED", "TEMPORARY_RATE_LIMIT"}:
                self.until = max(self.until, now + delay)
            elif category == "INVALID_MODEL_OUTPUT" and delay:
                self.until = max(self.until, now + delay)
            elif category in {"NETWORK_TIMEOUT", "TRANSIENT_SERVER_ERROR", "PROVIDER_OVERLOAD"}:
                self.failures += 1
                if probe or self.failures >= self.threshold or delay:
                    self.until = max(self.until, now + max(delay, self.recovery))
            elif probe:
                self.until = now + self.recovery

    async def complete(self, messages, validate: Callable[[str], T], request_deadline: float) -> T:
        loop = asyncio.get_running_loop()
        deadline = min(request_deadline, loop.time() + self.budget)
        retryable = {"NETWORK_TIMEOUT", "TRANSIENT_SERVER_ERROR", "PROVIDER_OVERLOAD",
                     "INVALID_MODEL_OUTPUT", "TEMPORARY_RATE_LIMIT", "SHARED_QUOTA_EXHAUSTED"}
        category = "AI_PROVIDER_UNAVAILABLE"
        for attempt in range(self.attempts):
            if deadline <= loop.time():
                break
            try:
                async with asyncio.timeout_at(deadline):
                    async with self.slots:
                        key, probe = await self._lease(loop.time())
                        category, delay = "NETWORK_TIMEOUT", 0.0
                        try:
                            request_messages = messages
                            if attempt and previous_category == "INVALID_MODEL_OUTPUT":
                                request_messages = [
                                    *messages,
                                    {"role": "user", "content": "Return only the requested JSON object. Recheck schema, source literals and outcomes."},
                                ]
                            response = await self.http.post(
                                ENDPOINT, headers=key.authorization(), timeout=deadline - loop.time(),
                                json={
                                    "model": self.model, "temperature": 0, "max_completion_tokens": 6144,
                                    "response_format": {"type": "json_object"}, "messages": request_messages,
                                },
                            )
                            if response.is_success:
                                category = "INVALID_MODEL_OUTPUT"
                                if any(response.headers.get(f"x-ratelimit-remaining-{name}") == "0"
                                       for name in ("requests", "tokens")):
                                    delay = recovery_delay(response.headers, self.cooldown)
                                choice = response.json()["choices"][0]
                                if choice["finish_reason"] != "stop":
                                    raise ValueError("Incomplete response")
                                result = validate(choice["message"]["content"])
                                category = None
                                return result
                            category = classify(response)
                            if response.status_code == 429:
                                delay = recovery_delay(response.headers, self.cooldown)
                            elif response.headers.get("retry-after") and category in retryable:
                                delay = recovery_delay(response.headers, self.recovery)
                        except (httpx.RequestError, TimeoutError):
                            category = "NETWORK_TIMEOUT"
                        except (ValueError, KeyError, IndexError, TypeError, RecursionError):
                            category = "INVALID_MODEL_OUTPUT"
                        finally:
                            await self._record(key, probe, category, loop.time(), delay)
            except TimeoutError:
                break
            logger.info("groq_attempt_failed category=%s attempt=%d", category, attempt + 1)
            if category not in retryable or attempt + 1 == self.attempts:
                break
            previous_category = category
            backoff = min(self.max_backoff, self.base * 2 ** attempt)
            wait = max(delay, backoff + random.uniform(0, backoff / 4), self.until - loop.time())
            if loop.time() + wait >= deadline:
                break
            await asyncio.sleep(max(0, wait))
        raise ProviderFailure(category) from None
