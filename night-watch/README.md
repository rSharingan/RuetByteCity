# Night Watch

Night Watch is a FastAPI service for the RUET Byte City hackathon. It accepts the official event envelope, orders events by night and sequence, and commits banking effects together with the response used for replay. Money responses report available balance in whole Taka.

## Run locally

Use Python 3.11 or newer. From `night-watch`, create the environment, install dependencies, and run the full test suite in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
```

On macOS or Linux, use `python3 -m venv .venv` and `.venv/bin/python`. Run one Uvicorn worker. Night state and replay records are local to the process and are reset on restart.

The full test command also runs the earlier upstream transaction demo in `legacy_demo/`. Its minor-unit API and tests use their own package. The production entry point is `app.main:app`.

## Deploy behind HTTPS

Use Python 3.11 and the `night-watch` deployment root. Install with `python -m pip install -r requirements.txt`. Set Groq credentials in the host's secret store. Use this start command on a Linux host with a shell:

```sh
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1
```

Configure one instance and one worker, with a public HTTPS ingress terminating TLS. Point the platform's HTTP health check at `GET /health`. Expect HTTP 200 and `{"status":"ok"}`. Forward `POST /decide` to the same instance and give ingress a response timeout above eight seconds. Keep the instance running and avoid restarting or replacing it during a night. A restart loses accounts, holds, sequencing, cached replies, and active rules. [TLS proxy guidance](https://fastapi.tiangolo.com/deployment/https/)

See the [Render submission runbook](docs/HACKATHON_SUBMISSION.md) for the Blueprint, repository release gate, and public Night 0 probe. The [final readiness report](docs/FINAL_SUBMISSION_READINESS.md) records the banking and deadline checks.

## Groq rule compilation

The service loads the project-local `.env` when it starts. Keep an existing file. For a new checkout, copy [.env.example](.env.example) to `.env` and populate authorized Groq credentials. Supported names include `api_key1` and other numbered equivalents, `GROQ_API_KEY_1` and its numbered equivalents, and `GROQ_API_KEY`. The default Groq-hosted model is `qwen/qwen3.8-27b`. See [key selection and quota handling](docs/API_KEY_MANAGEMENT.md).

To run the fixture without spending provider quota:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_night_0.py
```

## API and sequencing

- `GET /health` returns HTTP 200 with `{"status":"ok"}`.
- `POST /decide` accepts all 15 official event types. Start each night with `SESSION_START` at seq 1. Subsequent events identify the night and slot using `session_id` and `seq`. For the full wire format, see the [Problem Statement](Night_Watch_Problem_Statement.pdf).
- Events use strict types, integer whole Taka and Bangladesh timestamps at whole-second precision. Unlisted fields are ignored for validation and processing. Replay compares the complete parsed JSON payload, including unknown fields and timestamps, independently of object key order.
- Each night has its own pending queue and committed history. After the configured gap wait, the worker advances to the smallest buffered sequence. Late deliveries of skipped slots return `STALE_SEQ`. Body reading, validation, sequence waits and compilation share a cutoff of 6.8 seconds from when the API handler starts. The remaining time is available for final response handling and network overhead.
- Responses and compilation failures are cached as status and serialized JSON. Identical in-flight requests share one result. A changed payload for a committed or pending slot returns `PAYLOAD_MISMATCH`. Validation errors do not claim a slot.

## Architecture

```mermaid
flowchart LR
    route["POST /decide"] --> identity["Canonical payload and slot identity"]
    identity --> validation["Official event and account validation"]
    identity --> replay["Return or join an existing reply"]
    validation --> queue["Per-night ordered queue"]
    queue --> processor["EventProcessor"]
    processor --> compiler["Local parser and centralized Groq compiler"]
    processor --> bank["Banking actions and analyst verdicts"]
    bank --> rules["Active compiled evaluator"]
    compiler --> history["Night history and response cache"]
    bank --> history
    processor --> history
    history --> reply["Committed ledger and original HTTP response"]
```

`SESSION_START` opens the session and initializes accounts and configuration. `SESSION_END` acknowledges and retains replay state. The hybrid compiler tries the deterministic parser first and sends unresolved rules to Groq for validated translation. The evaluator uses historical features and banking facts locally. A failed start leaves the session with its configured default. A failed update keeps the previous active ruleset. Both failures consume their sequence and replay the original `422 COMPILATION_FAILED`.

The ledger stores posted and reserved balances, hold history, freeze state and confirmed payees. Capture finalizes a debit from a reservation and credits an internal receiver when applicable. Analyst capacity counts holds issued in each dated Dhaka hour, including holds resolved during that hour. Open holds remain reserved through elapsed time and SESSION_END. [The implementation report](docs/BANKING_ACTIONS_IMPLEMENTATION_REPORT.md) describes the ledger, atomic publication and verification status.

## Night 0

From `night-watch`, start the production app locally in one terminal:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Open a second terminal in the same directory and replay the official fixture over HTTP:

```powershell
.\.venv\Scripts\python.exe scripts\replay_night_0.py http://127.0.0.1:8000 --allow-loopback
```

Expect five successful health replies and `Night 0: 7/7 passed, 0 mismatches, 0 not attempted`. The replay sends sequence 4 ahead of sequence 3. Sequence 6 returns `HOLD` with `ACCOUNT_TAKEOVER`, rule `R-ATO-03`, and 65,000 Taka available after reserving 15,000 Taka. The official fixture compiles locally and needs no Groq credentials. Stop Uvicorn with Ctrl+C when finished.

`tests/test_night_0.py` also runs this fixture in the test suite. `tests/test_upstream_velocity.py` checks the teammate velocity rule through `/decide`, including a retried hold and a retried analyst verdict for an internal transfer.
