# ESP32 to stress-ML bridge

See the [architecture and data flow](../architecture.md) for how the services connect.

The ESP32 pushes ten-second JSON batches over HTTP to the backend, directly or through Android. The backend stores immutable batches in SQLite. A separate worker polls the backend for 60-second windows and calls the teammate’s private ML API. The worker submits a prediction or skip to the backend, which stores it with the window ID. The worker and ESP32 never open SQLite.

## Windows one-command setup

Run the one-line installer from the [root README](../README.md#windows-quick-start) in a new folder. It sets up a local Python 3.11 runtime, separate app and ML environments, and a `Start-MDP.cmd` launcher. It uses the bundled model from ML commit `67e4226`.

If a dependency download times out, rerun setup from the same folder. It reuses the source folders, Python environments, and completed package downloads.

Open `Start-MDP.cmd` for later runs. The backend listens on port 8000, ML on 8001, and Streamlit on 8501. The launcher opens PowerShell, shows each service's logs, and opens the dashboard. It prints `Waiting for ESP32 uploads...` until the backend receives data. Choose **Live** in Streamlit. Press Ctrl+C in the launcher window to stop the stack. Service logs are in `mdp/logs/`.

Open `Start-MDP-Demo.cmd` to present without hardware. It uses separate local ports (8100, 8101, and 8511) and temporary SQLite storage. It calibrates the real model with synthetic data, then uploads synthetic monitoring batches. In the browser choose **Explore demo > Live** to see the model's results. Service logs are in `mdp/logs/demo/`.

Keep `mdp/.env` and the SQLite database to reuse your device credentials and saved data. Configure the ESP32 once using the advertised backend URL, device ID, and device token. The token is in `mdp/.env` or can be shown privately by running `.\Start-MDP.cmd -ShowDeviceToken`. If Windows Firewall prompts for Python, allow it on the private network used by the ESP32. Reserve the computer's LAN IP to keep the advertised device URL stable.

The stack stores incoming readings immediately. Run the resting calibration below before scoring live four-channel data.

This is a single-device pilot. Its API implements ingest, ML window listing and details, prediction writes, device listing and the latest dashboard snapshot. Historical dashboard and user feedback endpoints in the handover design are outside this bridge. An ESP32 HTTP uploader or Android raw-sample relay must send batches using the endpoint below.

## Start the backend on Windows or Linux

Install Python 3.10 or newer. Open a terminal in the repository root and run:

```powershell
py backend/start.py
```

On Linux, use `python backend/start.py`. The launcher creates `.venv`, installs the dependencies, and starts the API on port 8000. It prints the backend URL, device ID, and device token. Give those three values to the ESP teammate privately. Press Ctrl+C to stop the server.

The first run saves the credentials and URL in `.env`. Reuse this file on every run. By default the launcher detects the laptop's LAN IP once and saves it. Reserve that IP on your router, or provide a stable address on first setup, for example `py backend/start.py --url http://192.168.1.50:8000`. On Windows, allow Python through the firewall for your private network if the ESP32 cannot connect. Use HTTPS for deployed access.

The local API docs are at `http://127.0.0.1:8000/docs`. The ML worker starts separately using the instructions below.

## Manual backend setup

For an existing installation, update your environment variable names to the `BACKEND_*` names shown below. Set `BACKEND_DB` and `BACKEND_WORKER_STATE` to the paths you already use, and carry over the same IDs and tokens. Generate fresh values only when provisioning a new installation.

From the MDP repository root, install `backend/requirements.txt` in an isolated Python environment. Use the same backend environment for the worker.

```sh
python -m pip install -r backend/requirements.txt
export BACKEND_DEVICE_ID="$(python -c 'import uuid; print(uuid.uuid4())')"
export BACKEND_USER_ID="$(python -c 'import uuid; print(uuid.uuid4())')"
export BACKEND_DEVICE_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export BACKEND_ML_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export BACKEND_USER_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export BACKEND_DB="$PWD/backend/backend.sqlite3"
export BACKEND_WORKER_STATE="$PWD/backend/backend-worker.json"
export BACKEND_SOURCE=wearable
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Keep these settings stable across restarts and share only the relevant bearer token with each client. Set `BACKEND_SOURCE=synthetic` with a separate database, IDs and credentials for integration fixtures. The DB binds to its configured identity at startup. For a physical device, use a backend URL reachable from the ESP32 or Android gateway and terminate HTTPS at the backend host or reverse proxy. The loopback URL is only for local tests.

## Start the ML service and worker

From the repository root, clone the ML service into the ignored local folder if you need a checkout:

```sh
git clone https://github.com/kshitij-glitch/stress-ml-pipeline.git ml
```

In the ML checkout, create a separate environment and install its `requirements.txt`. The integration was verified against commit `67e4226`. Run:

```sh
export STRESS_USER_MODELS_DIR=/path/to/private/runtime/models
python -m uvicorn src.api:app --host 127.0.0.1 --port 8001
```

If you used the backend launcher, open a second terminal in the MDP checkout and run `py backend/start.py --worker --ml-url http://127.0.0.1:8001` on Windows. Use `python` on Linux. The launcher reuses the saved settings. The worker prints **Connected to ML** once the backend accepts its token and the ML health check reports ready.

For manual setup, use the MDP checkout in another terminal with the same backend settings:

```sh
export STRESS_ML_URL=http://127.0.0.1:8001
python -m backend.worker
```

Run one instance per checkpoint file. The worker retries transient failures. It persists the exact result before submitting it, so a restart after an ambiguous response can replay it. Use a new `BACKEND_MODEL_VERSION` and `BACKEND_WORKER_STATE` when changing threshold, calibration, or artifact identity. A fresh checkpoint reads the monitoring backlog from the start. Keep the existing checkpoint for ordinary restarts. For a compatible four-stream device, calibrate before starting the monitoring worker. Use three contiguous, non-overlapping 60-second windows from a single capture session tagged `calibration`:

```sh
python -m backend.worker --calibrate WINDOW_ID_0 WINDOW_ID_60 WINDOW_ID_120
```

Use `GET /api/v1/ml/windows?purpose=calibration&session_id=SESSION_UUID` with the ML token to find those IDs.

A result with `calibration_required` is stored as a skip for that model version. To process those windows after calibration, start the worker with a new model version and checkpoint.

## Start the dashboard

From `dashboard/`, install `requirements.txt` in a separate Python environment. With the backend running, use that environment to run `python start.py`, then open `http://127.0.0.1:8501`. The launcher reads the dashboard user token from the backend's local `.env`. Sign in for Live mode, or choose Explore demo and switch to Live when ready.

For demo data without a backend, run `python -m streamlit run app.py` from `dashboard/`.

## Send a batch

`POST /api/v1/devices/{device_id}/batches`, with the device bearer token and JSON. For example, save this as `batch.json`, replace the session UUID and anchor with fresh values, then send it with `python -m backend.send_batch batch.json`. This example demonstrates an unavailable raw capture. Real available channels contain exactly ten seconds of samples at their declared rates.

```json
{
  "session_id": "6503912a-7371-4bfc-8d96-739286bdce55",
  "session_started_at": "2026-01-01T12:00:00Z",
  "purpose": "monitoring",
  "source": "wearable",
  "sequence": 0,
  "rates": {"ppg_hz": 100, "acc_hz": 50, "temp_hz": 1},
  "quality": {"ppg": "unavailable", "acc": "unavailable", "temp": "unavailable", "heart_rate": "ok"},
  "ppg_ir_counts": null,
  "acc_g": null,
  "skin_temp_c": null,
  "heart_rate_bpm": 72
}
```

Use UTC capture time, monotonically increasing sequence within a session, raw IR counts, raw XYZ acceleration in g, skin temperature in °C and optional processed BPM. The same POST from a gateway or ESP32 returns 201 on creation and 200 on an exact replay. A changed batch at the same sequence returns 409. Batches can arrive out of order. Confirm the latest reading and prediction with:

```sh
curl -fsS "http://127.0.0.1:8000/api/v1/devices/$BACKEND_DEVICE_ID/latest" -H "Authorization: Bearer $BACKEND_USER_TOKEN"
```

The current upstream model requires EDA. The three-sensor wearable profile saves data and records an explicit skip, keeping the original samples intact. The opt-in `BACKEND_ENABLE_EDA=1` compatibility profile accepts real EDA in `eda_us` with `rates.eda_hz` and `quality.eda`; it is also usable in an isolated synthetic test. No EDA hardware is required to exercise the three-sensor path. The four-channel path maps samples to the existing service’s BVP, ACC, TEMP and EDA inputs and passes through declared rates. Accuracy with MAX30102 ADC units and your device configuration still needs real wearable validation.

## Software-only demo

From the repository root, run:

```powershell
py backend/start.py --demo
```

On Linux, replace `py` with `python`. The demo uploads six synthetic batches, saves them in temporary SQLite storage, runs the worker with a fixed mock response, and prints the dashboard's latest reading and prediction. Expect `demo_mode: "mock_ml"`, 72 BPM, and `stress_probability: 0.72`. The demo uses separate credentials and leaves the normal backend settings untouched.

To exercise the actual model, start the ML service from its own checkout on port 8001 with a separate `STRESS_USER_MODELS_DIR` for test baselines. Its checkout includes `models/global_stress_model.joblib`. Then run:

```powershell
py backend/start.py --demo --ml-url http://127.0.0.1:8001
```

This sends a three-minute synthetic resting capture for calibration, then scores a separate 60-second monitoring window. Look for `demo_mode: "upstream_ml"` and `latest_prediction.status: "scored"`. The model computes the score from synthetic signals. The demo confirms integration and storage. Wearable accuracy needs real captures.

## Verify the bridge

Install pytest in the backend environment and run:

```sh
STRESS_ML_TEST_REPO=/path/to/stress-ml-pipeline python -m pytest -q backend/tests
```

The upstream test needs the ML dependencies importable in the test environment. It uses the checkout’s artifact and a private temporary personalization directory. The synthetic four-channel path checks calibration and prediction through the actual upstream FastAPI app. The three-channel path verifies an explicit skip without making a request to upstream.

## Find where a request failed

From the repository root on the worker host, check the backend connection, the worker's backend token, and the ML service:

```sh
python -m backend.diagnose --backend http://127.0.0.1:8000 --role ml --ml http://127.0.0.1:8001
```

Use `py` on Windows if needed. Replace these loopback addresses for services on other machines. Use `--role device` for the ESP credential or `--role user` for the dashboard credential. The checker uses tokens from the environment or existing `.env`, never prints them, and exits with status 1 if a check fails.

Run `py backend/start.py --debug` on Windows or `python backend/start.py --debug` on Linux. Start the worker in its own terminal with `python -m backend.worker --debug` after setting its environment. Keep both terminals open when testing.

| What you see | Where to look |
| --- | --- |
| `/health` times out | Open `http://127.0.0.1:8000/health` on the backend laptop first. If that works but the LAN URL fails from another device, check the saved LAN address, Wi-Fi, and inbound TCP port 8000. |
| `/health` returns `{"status":"ok"}` | The API is running and can read SQLite. Check the worker terminal separately for ML connectivity. |
| `401` or `403` | Check the bearer token and role. For device uploads, also compare the JSON source with the provisioned source. The backend terminal logs the rejection reason. |
| `400`, `409`, `413`, or `422` | Check the logged reason or invalid field names. Common causes are malformed JSON, a changed replay, a batch over 128 KiB, and mismatched sample counts. |
| `Batch saved` with `windows_created=0` | Check the session ID and sequence number. A window needs six consecutive batches in the same session. |
| `backend request failed` in the worker | Check the backend URL, API status, and ML bearer token. |
| `ML prediction request failed` in the worker | Check the ML service URL and the reported HTTP status. |
| `Result submitted` with `status=skipped` | Read the logged reason. The dashboard API also returns it. |

To trace a case, match the session ID and sequence in the backend terminal, then the window ID in the worker and prediction logs. Share those log lines when asking for help. The launcher's device-token line is for private device setup.
