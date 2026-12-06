# MDP wearable backend and ML bridge

The backend is ready for an integration pilot. It has been tested over HTTP with ESP-format batches and against the teammate’s unchanged FastAPI service with synthetic four-channel data. Live wearable scoring still needs a real capture and validation run.

```text
ESP32-S3 → Shadow FastAPI → SQLite
                ↑
                └── worker → teammate's ML service
```

The ESP32 sends one batch every 10 seconds. The worker reads stored 60-second windows, calls the ML service, and returns a prediction or skip to Shadow. Shadow stores the result and exposes it through the latest-device API.

## Team handoff

| Team | What to do next |
| --- | --- |
| **Backend** | Start Shadow and the worker, enable the four-channel profile with `SHADOW_ENABLE_EDA=1`, and supply the reachable backend URL, device UUID and scoped token to firmware. This pilot includes ingest, window reads, prediction writes and the latest-device API. Dashboard history and feedback are follow-up work. |
| **Firmware** | Ship a Wi-Fi uploader or Android relay that POSTs a batch to `/api/v1/devices/{device_id}/batches` every 10 seconds. Send raw MAX30102 IR PPG, MPU6050 XYZ acceleration in g, MLX90614 object temperature in °C, and calibrated GSR conductance in µS. Include the actual sample rates, quality, UTC session anchor and sequence. Keep the same payload on retry. Follow the [firmware API contract](docs/ESP32_API_CONTRACT.md). |
| **ML** | Run the existing FastAPI service and confirm the input mapping on real ESP32 recordings: PPG scaling and actual rates, GSR conductance and electrode placement, and temperature readings. Agree on the artifact version and threshold. The current API already accepts all four channels. Its performance on the wearable determines whether the artifact needs adjustment or retraining. |

## Run the two services

1. Follow the [backend runbook](backend/README.md) to start Shadow, create scoped credentials and run its worker.
2. In a separate checkout and Python environment, run the [teammate’s ML repository](https://github.com/kshitij-glitch/stress-ml-pipeline/tree/67e42265f3991768b58044d439fbffd69510bccf) at the tested revision `67e42265f3991768b58044d439fbffd69510bccf`. Start it with `python -m uvicorn src.api:app --host 127.0.0.1 --port 8001` and set `STRESS_ML_URL` on the Shadow worker. The integration uses the ML project over HTTP from its own checkout.
3. Collect a three-minute resting capture tagged `calibration`. Run the worker’s calibration command with three adjacent non-overlapping 60-second window IDs from that session. Then send six consecutive monitoring batches to create one 60-second prediction window.
4. Check `GET /api/v1/devices/{device_id}/latest` using the user token. Verify that the captured reading and the stored prediction or skip reference the correct session and window.

The tested backend is a single-device pilot. Use a separate database, credentials and source setting for synthetic fixtures. Keep live credentials and recordings out of Git.
