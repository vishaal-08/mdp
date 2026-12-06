# ML guy handoff

Run the existing [stress-ml-pipeline FastAPI service](https://github.com/kshitij-glitch/stress-ml-pipeline/tree/67e42265f3991768b58044d439fbffd69510bccf) and validate it on data from our wearable. Shadow owns ingest, SQLite and prediction records. Its worker packages stored windows and calls your existing `/calibrate` and `/predict` endpoints. You can start with the current API and artifact.

## 1. Start your service

In the ML checkout, use that project’s Python environment and dependencies. The bridge was tested against commit `67e42265f3991768b58044d439fbffd69510bccf`.

```sh
export STRESS_USER_MODELS_DIR=/path/to/private/runtime/models
python -m uvicorn src.api:app --host 127.0.0.1 --port 8001
```

Use the loopback address when both services run on the same machine. Give the backend owner a privately reachable service URL if running on another host. Keep the user models directory persistent and writable. Tell the backend owner the model release or artifact identifier and the threshold to use. The worker version should change when the effective artifact, threshold or calibration changes so stored results remain traceable. The [backend runbook](backend/README.md) has the worker startup and calibration commands.

## 2. Verify the input mapping

The worker concatenates six consecutive ten-second batches and submits one raw 60-second window. It sends the actual rates in `signals.sampling_rates`. The worker passes samples through directly without model-specific rescaling or resampling.

| Key your API receives | Source | Proposed device rate | What to verify |
| --- | --- | --- | --- |
| `BVP` | MAX30102 raw IR ADC counts | 100 Hz | Check clipping, optical contact and whether the raw amplitude and offset need conversion to the model’s training BVP representation. |
| `ACC` | MPU6050 ordered XYZ acceleration in g | 50 Hz | Confirm units, placement and whether the current motion threshold behaves sensibly on the wearable. |
| `TEMP` | MLX90614 skin-object temperature in °C | 1 Hz | Confirm placement, stability and whether the trained temperature features remain meaningful at the device rate. |
| `EDA` | Calibrated GSR conductance in µS | 4 Hz | Confirm electrode placement, calibration and plausible ranges on resting and moving recordings. |

The checked-in model uses 27 features and 60-second windows with a 10-second stride. Its WESAD defaults are 64 Hz BVP, 32 Hz ACC, 4 Hz TEMP and 4 Hz EDA. Use explicit rates for our device. An HTTP 200 confirms that the API can process the payload. Check live signal compatibility and prediction quality before treating the result as a reliable stress estimate. [Feature extraction source](https://github.com/kshitij-glitch/stress-ml-pipeline/blob/67e42265f3991768b58044d439fbffd69510bccf/src/feature_extraction.py)

## 3. Run a real-device check with the backend owner

1. Ask firmware for a clean **three-minute resting capture** marked `calibration`. Note the capture session ID, all measured sampling rates, IR settings, GSR conversion and electrode placement.
2. Start the ML service. Have the backend owner run `python -m backend.worker --calibrate <window-0> <window-60> <window-120>` with three adjacent, non-overlapping windows from that same session. Confirm that the service creates a baseline for the backend user ID.
3. Capture a separate session marked `monitoring`. Start the worker, then have the backend owner confirm that the first monitoring window produces a result in the device’s `/latest` response. Compare it to the model output for the same window.
4. Verify a clean seated recording, a high-motion segment, and a segment with GSR contact loss. Shadow should save a scored result for a usable window and an explicit skip for high motion or a missing required signal. The worker maps the upstream high-motion flag to a skip so the returned fallback class does not appear as a non-stress result.
5. Report the exact artifact and commit, supported rates and preprocessing, threshold, real-device results, and remaining limitations. If the recorded signals differ too much from training, agree on a conversion or a validated updated artifact before the pilot uses live scores.

The current bridge stores calibration-linked predictions and supports the upstream scoring API. Dashboard feedback and automatic personalization are follow-up work for the backend. Firmware details are in [ESP_GUY.md](ESP_GUY.md).
