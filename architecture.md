# Architecture

The ESP32 talks to the backend over HTTP. The backend API is the only process that opens SQLite. A separate worker gets windows over HTTP, calls the ML service, and posts the result back. The dashboard reads the backend API.

| File | What it does |
| --- | --- |
| `backend/main.py` | Runs the FastAPI server. Checks bearer tokens and requests, saves batches, assembles windows, and serves the dashboard and ML routes. |
| `backend/contracts.py` | Checks batch fields, rates, sample counts, quality flags, and prediction fields. |
| `backend/store.py` | Opens SQLite and creates tables for the deployment, sessions, batches, windows, and predictions. |
| `backend/worker.py` | Fetches monitoring windows, prepares signals, calls ML, and saves the worker's progress. It also has a calibration command. |
| `backend/demo.py` | Sends synthetic batches through the backend and prints the dashboard response with mock or real ML. |
| `backend/diagnose.py` | Checks network access, health endpoints, and backend credentials without writing data. |
| `backend/start.py` | Sets up the Python environment, saves the device credentials and URL, and starts the server on Windows or Linux. |
| `backend/send_batch.py` | Sends a saved JSON batch over HTTP with retries, useful for checking the ESP upload path. |
| `backend/tests/test_bridge.py` | Tests ingestion, worker behavior, and the dashboard response. It can also test the real ML service on synthetic samples. |
| `backend/requirements.txt` | Lists Python packages required for the server and worker. |
| `backend/__init__.py` | Marks the directory as a Python package so Python can run its modules from the root. |
| `.gitignore`, `backend/.gitignore` | Keep local runtime data, secrets, and Python tooling files out of commits. |
| `README.md`, `backend/README.md` | Where to start and how to run the backend. |
| `ESP_GUY.md`, `ML_GUY.md`, `DASHBOARD.md` | What each teammate sends or reads. |
| `basic_working.md`, `architecture.md`, `AGENTS.md` | Data flow, file map, and agent setup and ownership rules. |

The firmware, ML implementation, and dashboard application belong to their respective teammates. This checkout contains the backend and their handoff docs.

## Project legend

| Term | What it means here |
| --- | --- |
| ESP32 | The wearable board that collects sensor readings and uploads them in 10-second batches. An Android relay can forward the batches. |
| Backend | The Python API and worker in this repository. They receive readings, store data in SQLite, send windows to ML, and serve results to the dashboard. |
| SQLite | The database file the backend uses to keep sensor batches, windows, and predictions. |
| ML service | The teammate's separate Python service. It creates a resting baseline and estimates stress probability from a window of sensor data. |
| Dashboard | The screen that shows sensor readings and stress results. It gets data from the backend over HTTP. |
| API endpoint | A method and URL path that a program calls. `GET` reads data and `POST` sends data for processing or storage. |
| Bearer token | The credential sent in the `Authorization` header. The backend gives the ESP32, worker, and dashboard different tokens. |
| Window | Six consecutive batches from one capture session, covering 60 seconds. |

## Backend API legend

Paths start with the backend base URL. Replace `{device_id}` or `{window_id}` with the actual UUID.

| Method and path | Who calls it | What it does |
| --- | --- | --- |
| `GET /health` | Anyone checking connectivity | Checks that the API can read SQLite and returns a simple status. |
| `GET /api/v1/devices/{device_id}/ping` | ESP32 or relay | Verifies the device ID and token without uploading a batch. |
| `POST /api/v1/devices/{device_id}/batches` | ESP32 or relay | Saves one 10-second sensor batch and returns a receipt. |
| `GET /api/v1/ml/windows` | Worker or backend operator | Lists available 60-second windows. Supports pagination and filtering for calibration or monitoring. |
| `GET /api/v1/ml/windows/{window_id}` | Worker | Reads one window and its six stored batches. |
| `POST /api/v1/ml/predictions` | Worker | Saves the stress prediction or the reason scoring was skipped. |
| `GET /api/v1/devices` | Dashboard | Lists the configured device with its ID, name, and source. |
| `GET /api/v1/devices/{device_id}/latest` | Dashboard | Reads the latest sensor summary, stored prediction, and data freshness for the device. |

## ML API used by the worker

These paths use the separate ML service base URL.

| Method and path | What it does |
| --- | --- |
| `GET /health` | Checks that ML is reachable and can load its model. |
| `POST /calibrate` | Uses three minutes of resting data to create a baseline for the user. |
| `POST /predict` | Scores a 60-second monitoring window and returns stress probability and a high-motion flag. |
