# Groq credentials and recovery policy

Provider detected: **Groq**. Configured credentials: **3**. The local `.env` was preserved.

## Configuration

Copy [the placeholder file](../.env.example) when starting a new checkout. For an existing local file, keep its entries and add optional settings as needed. The service accepts `api_key1`, `api_key2`, and other numbered names of that form, numbered `GROQ_API_KEY_1` names, and the single `GROQ_API_KEY` name. The latter has precedence when set. Other entries sort by numeric suffix. Process environment values override matching file entries. Blank values and duplicate credentials are skipped. The default model is `qwen/qwen3.8-27b`, served by Groq. [Groq model documentation](https://console.groq.com/docs/model/qwen/qwen3.8-27b)

Only the centralized client attaches a credential to HTTPS requests to Groq. Credential objects redact their representation and reject pickling. The client disables inherited HTTP proxy settings and redirects, and logs only sanitized failure categories and attempt numbers. For reliable enforcement, use one app worker. In a multi-worker service, quota and recovery coordination would need shared state.

## Shared limits and credential selection

Groq rate limits apply to the organization. Projects can impose narrower limits and model permissions. Organization spend limits apply across credentials. As the project and organization of each configured key are unverified, the client assigns them to one shared scope and uses the first eligible credential. The reviewed Groq documentation defines no credential-specific restriction where switching keys is an approved recovery. The configured alternates are available for operator replacement of the primary credential. [Groq rate limits](https://console.groq.com/docs/rate-limits) · [Groq project policy](https://console.groq.com/docs/projects) · [Groq spend limits](https://console.groq.com/docs/spend-limits)

| Provider response | Behavior |
| --- | --- |
| 429, unit limit or unknown scope | Cool down the shared scope. Honor Retry-After and exhausted request/token resets. Use configured cooldown if absent. |
| Successful response reports no remaining requests or tokens | Record the shared recovery delay before another request. |
| 401, 403, billing restriction, unavailable model | Disable provider attempts for the process until the operator corrects configuration and restarts. |
| Invalid request | Stop retrying that request. |
| 408, timeout, connection error, 498, transient server error | Retry the same scope within the shared request budget. Repeated transient failures open the circuit. |
| Malformed or rejected model output | Reject it and allow a bounded correction attempt on the same credential. |

The retry controller defaults to three attempts, a four-second provider budget capped by the time left before the 6.8-second request cutoff, 200 ms base backoff, 1,000 ms maximum backoff before bounded jitter, and 60 seconds default quota cooldown. After repeated transient failures, a later request can claim one half-open recovery probe when the circuit timer elapses. Recovery is demand-driven. The HTTPX transport uses no provider SDK automatic retries. [Groq errors](https://console.groq.com/docs/errors) · [Groq Python SDK retry and error definitions](https://github.com/groq/groq-python#retries)

The local parser runs first and works without a credential. Unsupported English reaches the official `422 COMPILATION_FAILED` path if compilation remains unavailable. Credentials, provider diagnostics, and key indices stay outside that HTTP response.
