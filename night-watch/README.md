# Night Watch

Night Watch is a real-time banking fraud detection and decision engine for a hackathon demo. It uses Python, FastAPI, Pydantic, Uvicorn, and Pytest. Run it with one application worker. Sessions, event history, and simulated holds are stored in memory and reset on restart.

## Setup

From the `night-watch` directory, run these commands in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open [the health endpoint](http://127.0.0.1:8000/health) to see `{"status":"ok"}` or use the [interactive API docs](http://127.0.0.1:8000/docs) to try `POST /decide`.

## Example transaction

```json
{
  "event_id": "evt-001",
  "session_id": "session-001",
  "event_type": "transaction",
  "account_id": "account-001",
  "amount_minor": 250000,
  "currency": "BDT"
}
```

This returns HTTP 200 with `{"decision":"allow"}`. The demo holds transactions at BDT 10,000 or more for five minutes and blocks transactions at BDT 50,000 or more. Holds are simulated locally. An identical retry returns the original decision. Reusing an event ID with a different payload or using a session ID with a different account returns HTTP 409.

Run the test suite from `night-watch` with `python -m pytest` using the virtual environment's Python.
