# Night Watch

Night Watch is a backend scaffold for a real-time banking fraud detection and decision engine. It uses Python, FastAPI, Pydantic, Uvicorn, and Pytest. Session and event history will start in memory.

## Setup

From the `night-watch` directory, run these commands in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open [the health endpoint](http://127.0.0.1:8000/health) to see `{"status":"ok"}`. The [interactive API docs](http://127.0.0.1:8000/docs) show both routes. `POST /decide` validates the starter event payload and returns HTTP 501 for valid requests until decision processing is implemented.

The test modules contain docstrings for future tests. Once tests are added, run them with `python -m pytest` using the virtual environment's Python.
