# Night Watch final submission readiness

The application is prepared for an approved single-worker HTTPS deployment. The local verification used Python 3.11.9 and the project `.venv`. No public deployment was performed.

## Verification

| Check | Result |
| --- | --- |
| Final full pytest suite | 176 passed, 0 failed, 0 skipped in 20.44 s. |
| Focused banking, concurrency, Groq, compiler and Night 0 suite | 121 passed in 8.94 s before the two final deadline regressions were added. Both regressions are included in the final full run. |
| Standalone production Night 0 | 1 passed in 0.74 s. Seven responses matched with zero mismatches. |
| Dependency compatibility | The pinned direct requirements were satisfied in the working environment. `pip check` found no broken dependencies. |
| One-worker Uvicorn startup | Local process returned HTTP 200 and the expected GET /health body in 1,604.39 ms. The process was stopped after the check. |
| Whitespace and credentials | `git diff --check` passed. Git ignores `.env`, which is untracked. A Groq key-shaped string scan of source, tests, docs and the template found no matches. |
| Test warning | Starlette deprecates its HTTPX TestClient integration. Tests still passed. |

The full production Night 0 replay used the existing application and local compiler. The test prevents provider calls. Sequence 6 produced HOLD, ACCOUNT_TAKEOVER, R-ATO-03, no actions, and 65,000 Taka available. The four facts matched. The ledger retained 80,000 Taka posted and 15,000 Taka reserved after SESSION_END. [Night 0 fixture](../Night_Watch_Night_0.json)

## Performance and deadline

The in-process ASGI test sent 30 requests in reverse sequence order across three nights. Each night exhausted its hourly capacity and reconciled its posted and reserved funds. A separate HTTP test waited for a missing sequence for about 1.5 seconds, then called a mock provider that would otherwise stall for 12 seconds.

| Scenario | Min | Median | P95 | Max |
| --- | ---: | ---: | ---: | ---: |
| 30-request reversed wave, focused run | 3.98 ms | 14.55 ms | 26.69 ms | 26.87 ms |
| Gap plus stalled provider, focused run | 6,798.00 ms | 6,798.00 ms | 6,798.00 ms | 6,798.00 ms |
| 30-request reversed wave, final run | 4.73 ms | 16.40 ms | 28.17 ms | 28.38 ms |
| Gap plus stalled provider, final run | 6,791.51 ms | 6,791.51 ms | 6,791.51 ms | 6,791.51 ms |

The application starts a monotonic budget before reading the body. Body reading, validation, sequencing, Groq calls and retries draw from the same 6.8-second cutoff. The default four-second provider budget is still available when the official 1.5-second gap is the only earlier delay. The remaining time provides 200 ms to the internal seven-second target and 1.2 seconds to the official cutoff. Ordinary synchronous response work and transport overhead use that margin. A stalled upload produces the official malformed-JSON error without creating a session.

The worst-case test verified cancellation, cached 422 replay and the unchanged active rules and balances. A compiler that deliberately returned after cancellation could not activate its rules. A separate test verified that provider output received after cutoff does not enter the compilation cache. These are local measurements, with mocked provider latency and without public ingress or network overhead.

## Banking readiness

Banking implementation was preserved. Tests cover serial per-night mutation, exact whole-Taka balances, reservation and settlement, FRAUD release, LEGIT capture, INTERNAL transfers, Dhaka-hour capacity, FREEZE, retry and replay, and injected failure before commit. The load test independently checked reconciliation and ledger isolation across three nights.

## AI compiler readiness

Additional tests exercised an outcome-first nested paraphrase, a quoted Bangla value with whitespace, literal backslashes, undefined facts, and strict Boolean versus integer mismatch. Two reproduced parser defects were corrected. An `either` group now preserves the `missing or null` test, and quoted text from the incoming desk rule keeps its literal backslashes instead of undergoing a second decoding pass.

Groq tests exercised timeout handling, shared quota, bounded retry, invalid output, and single-probe recovery. Cache and deterministic fallback were covered by tests, including the production Night 0 replay. Shared quota restrictions do not trigger key rotation. No live Groq calls were made in this phase. The previous audit includes a separate live synthetic compilation. [Groq recovery policy](API_KEY_MANAGEMENT.md) · [Previous acceptance audit](NIGHT_WATCH_ACCEPTANCE_AUDIT.md)

## Deployment instructions

1. Set the deployment root to `night-watch` and use Python 3.11. Install the pinned direct dependencies with `python -m pip install -r requirements.txt`. Use a host that supports one always-on instance and outbound HTTPS to Groq.
2. Configure credentials through the host's secret store. Keep `.env`, the project virtual environment, local runtime binaries and logs out of the deployment source.
3. Set the start command below. Use one instance, one worker, and no development reload.
4. Terminate TLS at the platform ingress. Forward the two API routes to that instance. Set the proxy response timeout above eight seconds so it does not preempt the application. Trust forwarded headers only from the actual proxy if configuring them. [FastAPI HTTPS guidance](https://fastapi.tiangolo.com/deployment/https/) · [Uvicorn settings](https://www.uvicorn.org/settings/)
5. Configure an HTTP health check on `GET /health`, with an expected HTTP 200 result, a suggested ten-second interval, and a two-second per-check timeout. Allow startup time before counting failures. The route does not spend provider quota.
6. After approval, deploy and probe the public HTTPS URL. Confirm certificate validation, `GET /health` and an isolated synthetic `POST /decide` session before submitting the URL.

```sh
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1
```

| Variable | Purpose | Default |
| --- | --- | --- |
| `PORT` | Port assigned by the host and expanded by the startup shell | 8000 |
| `GROQ_API_KEY`, numbered `GROQ_API_KEY_1` entries, or numbered `api_key1` entries | Authorized Groq credentials. Choose one naming style where possible. | Unset |
| `GROQ_MODEL` | Groq-hosted model with JSON object output | `qwen/qwen3.8-27b` |
| `AI_MAX_ATTEMPTS` | Total attempts within the same budget | 3 |
| `AI_REQUEST_BUDGET_MS` | Provider budget, capped by remaining application time | 4000 |
| `AI_BASE_BACKOFF_MS`, `AI_MAX_BACKOFF_MS` | Backoff parameters before jitter | 200, 1000 |
| `AI_DEFAULT_COOLDOWN_SECONDS` | Shared quota cooldown when reset headers are absent | 60 |
| `AI_CIRCUIT_FAILURE_THRESHOLD`, `AI_CIRCUIT_RECOVERY_SECONDS` | Transient failure threshold and recovery delay | 3, 5 |

## Remaining risks

- A restart or rolling replacement loses session state, balances, hold records, active rules, cached replies and provider cooldown. Use one always-on replica, disable scale-to-zero, and avoid planned replacements during active evaluation. Automatic process restart can restore service availability but cannot restore an active night.
- The official 48-hour availability window, public TLS, network latency, actual hosted traffic, and hidden-test accuracy remain unverified.
- Conflicting continuing-rule matches use the existing isolated, provisional policy pending organizer clarification. Groq translation accuracy beyond exercised paraphrases remains unverified. The process cannot force-preempt long synchronous work or guarantee wall-clock latency under host contention.
- The configured primary credential was checked previously. Alternate credentials and organization-specific quota sizes remain unverified.

## Submission checklist

- [x] Run the complete suite, standalone production Night 0, banking invariant checks, and deadline and concurrency tests.
- [x] Verify ignored credentials, dependency resolution, and local single-worker startup.
- [ ] Obtain approval to publish the repository and deploy.
- [ ] Configure a single always-on instance, authorized credentials, HTTPS ingress, and a health probe.
- [ ] Verify the public base URL, health endpoint, and synthetic session after deployment.
- [ ] Submit the approved public HTTPS base URL, repository access for organizers, and the explanation video. [Problem Statement §§12–13](../Night_Watch_Problem_Statement.pdf)
