# ML handoff

I’ve made my backend work with your current ML API and tested calibration and scoring with your shipped model on synthetic data. We can use your existing endpoints for the first run. Our next job is to get both services running together and make sure they work with a real ESP32 capture.

## What I need from you

1. **Start your ML service** from your own [ML checkout](https://github.com/kshitij-glitch/stress-ml-pipeline/tree/67e42265f3991768b58044d439fbffd69510bccf). Use your Python environment and keep the user models folder writable so calibration survives a restart.

   ```sh
   export STRESS_USER_MODELS_DIR=/path/to/private/runtime/models
   python -m uvicorn src.api:app --host 127.0.0.1 --port 8001
   ```

   Port 8000 is for the backend. If you’re running ML on a different computer, bind it to a private address my worker can reach and send me the base URL. I’ll set `STRESS_ML_URL` on my side. Check `GET /health` first to make sure the service can load the model.

2. **Help me check a real capture.** Ask the ESP teammate for three minutes of good resting data with PPG, acceleration, skin temperature, and EDA. I’ll use that capture to run calibration. Then we’ll try one clean monitoring window and one with movement. Please check that the actual sample rates, IR counts, and EDA units make sense for your model and tell me which artifact and decision threshold to use.
3. **Tell me what you see if something fails.** Send me the endpoint, HTTP status, and the relevant error from your ML terminal. I can match that against the window ID in my worker log. Leave raw sensor samples and tokens out of shared logs.

## What my worker sends

I handle the ESP uploads and keep the original batches in SQLite. My worker sends `user_id` and `signals` to `POST /calibrate` for the three-minute resting capture. For `POST /predict`, it sends one 60-second monitoring window with the same fields, plus `threshold` and `rolling_ema_alpha: 0.0`.

| Key in `signals` | What you get | Suggested ESP rate |
| --- | --- | --- |
| `BVP` | MAX30102 raw IR counts | 100 Hz |
| `ACC` | XYZ acceleration in g, including gravity | 50 Hz |
| `TEMP` | Skin temperature in °C | 1 Hz |
| `EDA` | Calibrated GSR conductance in µS | 4 Hz |

The worker sends the actual rates in `signals.sampling_rates` using the same four uppercase keys. It passes the samples through as captured. Your training defaults are 64 Hz BVP, 32 Hz ACC, 4 Hz TEMP, and 4 Hz EDA, so please let me know if the ESP data needs conversion or resampling.

## What your service returns

Your API already returns the fields I need. For `POST /calibrate`, keep the successful response with `"status": "calibrated"`. For `POST /predict`, return HTTP 200 with one entry in `windows` for the 60 seconds I sent. Here’s the part my worker reads:

```json
{
  "windows": [
    {
      "start_sec": 0,
      "end_sec": 60,
      "stress_prob": 0.72,
      "is_high_motion": false
    }
  ]
}
```

The probability must be a number from 0 to 1, and `is_high_motion` must be `true` or `false`. Your existing response can keep its other fields. I use our agreed threshold to set the stress label, save the result against my window ID in SQLite, and serve it to the dashboard. If you flag high motion, I save a skip. If your API returns its current missing-baseline 404, I save a calibration-required skip. When required samples are missing or noisy, my worker skips before calling ML.

## Try it together without hardware

Once your service is up, I can run `python backend/start.py --demo --ml-url http://127.0.0.1:8001` from my backend checkout. It sends synthetic calibration and monitoring data, then prints what the dashboard would see. Please use a separate `STRESS_USER_MODELS_DIR` for this run because the demo creates a baseline for a new synthetic user. If I leave out `--ml-url`, the backend uses a fixed mock score for a quick check on my side.

## Quick connection check

From the backend repository on the machine running the worker, run this with the actual ML URL. On Windows, use `py` if needed.

```sh
python -m backend.diagnose --ml http://127.0.0.1:8001
```

If TCP fails, check the ML process, address, firewall, and port. If `/health` returns 500, check the ML server log and model artifact path. I can run `python -m backend.worker --debug` to see which request or window failed. See the [backend setup guide](backend/README.md) for the worker and calibration commands.

## ML follow-ups


Reviewed upstream `main` at `67e4226`. Our backend can calibrate and score synthetic four-channel data with the shipped model. These changes belong in the separate ML repository.

| Issue | What to change |
| --- | --- |
| An invalid sampling rate can crash a request. A zero rate returned HTTP 500 during the review. | Require positive integer rates for all four signals. Validate finite samples, XYZ shape, and compatible channel durations before computing features. Return a field-specific 400 or 422 for bad input. Add API tests for invalid rates and mismatched lengths. |
| The repository describes a three-minute baseline, but the ML API accepts shorter recordings. | Enforce and document the intended minimum in `/calibrate` and test the boundary. The backend already sends a full three-minute resting capture. |
| Missing calibration is identified by the wording of a 404 error. | Agree on a stable error code such as `calibration_required` with the backend owner before changing the response. Keep route errors and unrelated missing files distinct from a missing baseline. |
| The shipped model embeds scikit-learn version `1.9.1`, while the dependency file allows older versions. SciPy and HTTPX are also used directly by feature extraction and API tests, respectively. | Publish a tested dependency set for the artifact, declare direct dependencies, and add a clean-install test that loads the shipped model through `/health` and scores a window. |
| The API accepts free-form user IDs and writes user model files based on them. | Validate IDs before using them for file storage, restrict access to authorized callers, and keep the service on a private interface. The backend sends its own configured UUID. |
| The shipped model uses Empatica E4 inputs. The live ESP32 sends MAX30102 IR counts and different sampling rates. | Validate signal conversion, feature ranges, motion thresholds, and prediction quality with real four-channel captures. Share supported rates and units. For hardware without EDA, provide a separately validated model and input contract before enabling scoring. |
