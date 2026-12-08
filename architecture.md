# Architecture

The ESP32 talks to the backend over HTTP. The backend API is the only process that opens SQLite. A separate worker gets windows over HTTP, calls the ML service, and posts the result back. The dashboard reads the backend API.

| File | What it does |
| --- | --- |
| `backend/main.py` | Runs the FastAPI server. Checks bearer tokens and requests, saves batches, assembles windows, and serves the dashboard and ML routes. |
| `backend/contracts.py` | Checks batch fields, rates, sample counts, quality flags, and prediction fields. |
| `backend/store.py` | Opens SQLite and creates tables for the deployment, sessions, batches, windows, and predictions. |
| `backend/worker.py` | Fetches monitoring windows, prepares signals, calls ML, and saves the worker's progress. It also has a calibration command. |
| `backend/send_batch.py` | Sends a saved JSON batch over HTTP with retries, useful for checking the ESP upload path. |
| `backend/tests/test_bridge.py` | Tests ingestion, worker behavior, and the dashboard response. It can also test the real ML service on synthetic samples. |
| `backend/requirements.txt` | Lists Python packages required for the server and worker. |
| `backend/__init__.py` | Marks the directory as a Python package so Python can run its modules from the root. |
| `.gitignore`, `backend/.gitignore` | Keep local runtime data, secrets, and Python tooling files out of commits. |
| `README.md`, `backend/README.md` | Where to start and how to run the backend. |
| `ESP_GUY.md`, `ML_GUY.md`, `DASHBOARD.md` | What each teammate sends or reads. |
| `basic_working.md`, `architecture.md`, `AGENTS.md` | Data flow, file map, and agent setup and ownership rules. |

The firmware, ML implementation, and dashboard application belong to their respective teammates. This checkout contains the backend and their handoff docs.
