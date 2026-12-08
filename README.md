# MDP wearable stress monitoring

The ESP32 sends sensor data to the backend. The backend stores it in SQLite, sends 60-second windows to the ML service, and gives the dashboard the latest readings and stress result.

| If you work on | Start here |
| --- | --- |
| ESP32 or Android relay | [ESP handoff](ESP_GUY.md) for the upload URL, JSON fields, and retries |
| Stress model and calibration | [ML handoff](ML_GUY.md) for the service inputs, outputs, and wearable validation |
| Dashboard | [PhysioSense setup](dashboard/README.md) to run the Streamlit app and [Dashboard API](DASHBOARD.md) for the backend contract |
| Backend | [Backend setup](backend/README.md) for running and testing the API and worker |
| AI-assisted work | [AGENTS.md](AGENTS.md) for setup and team ownership rules |

Read [Basic working](basic_working.md) to follow one batch through the project. Use [Architecture](architecture.md) for the project legend, API endpoint guide, and file map.

The ML service can run from an independent local checkout inside this project:

```sh
git clone https://github.com/kshitij-glitch/stress-ml-pipeline.git ml
```

See [ML setup](ML_GUY.md) for how to start it alongside the backend.

## Run the backend

From the repository root on Windows, run this in PowerShell with Python 3.10 or newer:

```powershell
py backend/start.py
```

On Linux, run `python backend/start.py`. The launcher installs the dependencies and starts the API on port 8000. It prints the backend URL, device ID, and device token. Share those values privately with the ESP teammate.

Keep `.env` to reuse the same settings on restart. Reserve the backend laptop's LAN IP on your router if the ESP32 uses that IP to connect. See [backend setup](backend/README.md) for the ML worker, calibration, and troubleshooting.

## Try it without hardware

From the repository root on Windows, run `py backend/start.py --demo`. On Linux, use `python backend/start.py --demo`. This sends synthetic ESP batches through the backend and prints the dashboard JSON with a clearly labeled mock result. To use the teammate's running model, add `--ml-url http://127.0.0.1:8001`. See the [software-only demo guide](backend/README.md#software-only-demo) for details.
