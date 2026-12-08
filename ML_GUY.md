# ML handoff

Your part is to run the stress model, calibrate it, and tell the team which wearable signals and rates work. The backend handles the ESP uploads, SQLite, delivery to your API, and the dashboard API.

## Run your service

Use the existing [stress-ml-pipeline checkout](https://github.com/kshitij-glitch/stress-ml-pipeline/tree/67e42265f3991768b58044d439fbffd69510bccf). In that checkout, install its dependencies in its own environment and run:

```sh
export STRESS_USER_MODELS_DIR=/path/to/private/runtime/models
python -m uvicorn src.api:app --host 127.0.0.1 --port 8001
```

If the backend worker runs on another machine, give the backend owner a privately reachable URL. Keep the models directory writable and persistent. Tell the backend owner which artifact, calibration, and decision threshold to use. See [backend setup](backend/README.md) for the worker commands.

## What the backend sends and what ML returns

The worker calls `POST /calibrate` with `user_id` and `signals` for three minutes of resting data. It calls `POST /predict` with the same fields for one 60-second monitoring window, plus `threshold` and `rolling_ema_alpha: 0.0`.

| Key inside `signals` | Input | Suggested ESP rate |
| --- | --- | --- |
| `BVP` | MAX30102 IR ADC counts | 100 Hz |
| `ACC` | XYZ acceleration in g, including gravity | 50 Hz |
| `TEMP` | Skin temperature in °C | 1 Hz |
| `EDA` | Calibrated GSR conductance in µS | 4 Hz |

`signals.sampling_rates` uses those four uppercase keys and reports the device's actual rates. The worker concatenates batches in order and sends the samples unchanged. Confirm that the wearable units and rates are compatible with the feature extraction. The training defaults are 64 Hz BVP, 32 Hz ACC, 4 Hz TEMP, and 4 Hz EDA.

For calibration, the existing API returns `status: "calibrated"`. For prediction, the worker expects one entry in `windows` with `start_sec: 0`, `end_sec: 60`, a numeric `stress_prob` from 0 to 1, and an `is_high_motion` flag. It uses the configured threshold to set the label. A high-motion result becomes a skip. A missing baseline also becomes a skip. Absent or poor-quality signals can cause the worker to skip before calling ML.

## Check the wearable with the team

1. Ask the ESP teammate for 18 good batches in one resting calibration session and the device's actual rates, placement, and conversion settings.
2. Ask the backend owner to calibrate using the windows starting at 0, 60, and 120 seconds, then start a separate monitoring session.
3. Compare the backend's result with your API output for a clean window. Also try high motion and a lost sensor contact and confirm the dashboard can show the skip.
4. Share the validated rates, preprocessing, threshold, artifact revision, and remaining limits. Live stress accuracy still needs testing on the actual hardware.

## Check the worker-to-ML connection

From the computer running the backend worker, call `GET /health` on the ML URL. If both processes run on your laptop:

```sh
python -m backend.diagnose --ml http://127.0.0.1:8001
```

Run this from the backend repository root, or open `http://127.0.0.1:8001/health` in a browser on the service host. When ML runs on another machine, use its private hostname or LAN IP from the worker host. A successful health check confirms the service can load the model. Calibration and scoring still need their own test.

If TCP fails, check the ML process, bind address, firewall, and port. If HTTP returns `500`, check the ML server terminal and artifact path. Run `python -m backend.worker --debug` on the worker host to see which window failed and whether the failure came from the backend or ML. Share the service status and window UUID for debugging.

## Issues to fix in the ML service

Reviewed upstream `main` at `67e4226`. Our backend can calibrate and score synthetic four-channel data with the shipped model. These changes belong in the separate ML repository.

| Issue | What to change |
| --- | --- |
| An invalid sampling rate can crash a request. A zero rate returned HTTP 500 during the review. | Require positive integer rates for all four signals. Validate finite samples, XYZ shape, and compatible channel durations before computing features. Return a field-specific 400 or 422 for bad input. Add API tests for invalid rates and mismatched lengths. |
| The repository describes a three-minute baseline, but the ML API accepts shorter recordings. | Enforce and document the intended minimum in `/calibrate` and test the boundary. The backend already sends a full three-minute resting capture. |
| Missing calibration is identified by the wording of a 404 error. | Agree on a stable error code such as `calibration_required` with the backend owner before changing the response. Keep route errors and unrelated missing files distinct from a missing baseline. |
| The shipped model embeds scikit-learn version `1.9.1`, while the dependency file allows older versions. SciPy and HTTPX are also used directly by feature extraction and API tests, respectively. | Publish a tested dependency set for the artifact, declare direct dependencies, and add a clean-install test that loads the shipped model through `/health` and scores a window. |
| The API accepts free-form user IDs and writes user model files based on them. | Validate IDs before using them for file storage, restrict access to authorized callers, and keep the service on a private interface. The backend sends its own configured UUID. |
| The shipped model uses Empatica E4 inputs. The live ESP32 sends MAX30102 IR counts and different sampling rates. | Validate signal conversion, feature ranges, motion thresholds, and prediction quality with real four-channel captures. Share supported rates and units. For hardware without EDA, provide a separately validated model and input contract before enabling scoring. |

When running both services on one machine, keep the backend on port 8000 and ML on 8001. If ML runs on a different machine, bind it to a private address reachable from the worker and set `STRESS_ML_URL` on the backend host.

The backend now preserves the HTTP error for a wrong ML URL even when a gateway returns plain text. It records `calibration_required` only for the current ML service's missing-baseline response. ML source, artifacts, and user models stay in the teammate's checkout.
