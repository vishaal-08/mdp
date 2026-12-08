# ESP32 handoff

Your part is to collect sensor samples, keep their capture time, and send one JSON batch every 10 seconds. The backend checks and stores each batch in SQLite, prepares windows for ML, and gives the dashboard its readings and predictions. An Android relay can send the same JSON if it preserves the ESP's capture time, session, and sequence.

## Send a batch

Ask the backend owner for a base URL the ESP32 can reach, a device UUID, a device bearer token, and the expected source. Use HTTPS for a deployed backend. `127.0.0.1` on the ESP32 refers to the ESP32 itself.

```sh
curl -i "$BASE/api/v1/devices/$DEVICE_ID/batches" \
  -H "Authorization: Bearer $DEVICE_TOKEN" \
  -H 'Content-Type: application/json' --data-binary @batch.json
```

Save this example as `batch.json`. Use a new UUID and replace the timestamp with a recent UTC timestamp before sending. This example has a heart-rate estimate while the raw channels are unavailable. Match `source` to the provisioned device.

```json
{
  "session_id": "00000000-0000-4000-8000-000000000003",
  "session_started_at": "2026-01-01T12:00:00Z",
  "purpose": "monitoring",
  "source": "synthetic",
  "sequence": 0,
  "rates": {"ppg_hz": 100, "acc_hz": 50, "temp_hz": 1},
  "quality": {"ppg": "unavailable", "acc": "unavailable", "temp": "unavailable", "heart_rate": "ok"},
  "ppg_ir_counts": null,
  "acc_g": null,
  "skin_temp_c": null,
  "heart_rate_bpm": 72
}
```

| Field | What to send |
| --- | --- |
| `session_id` | A new UUID for a continuous capture session. Start a new session on reboot, clock re-sync that changes the capture anchor, or any change of rate or purpose. |
| `session_started_at` | The UTC start time of slot 0. Use RFC 3339 with up to milliseconds, for example `2026-01-01T12:00:00.000Z`. Sync the capture clock before starting. |
| `sequence` | Start at 0 and advance once per 10-second slot, including slots you cannot upload. Keep sequence numbers and session fields on retries. |
| `purpose` and `source` | `monitoring` or `calibration`, and `wearable` or `synthetic`. Repeat the same values and rates on every batch in the session. |
| `ppg_ir_counts` | Raw IR counts from the MAX30102 in sample order, integers from 0 to 262143. Declare the effective rate after sample averaging in `rates.ppg_hz` (1–200 Hz). |
| `acc_g` | Ordered `[x,y,z]` triples in g, including gravity (each axis −16 to 16). Use a stable orientation and axis order. Declare `rates.acc_hz` (1–100 Hz). |
| `skin_temp_c` | Skin temperature samples in °C (0–60). With MLX90614 use object temperature. Declare `rates.temp_hz` (1–10 Hz). |
| `heart_rate_bpm` | One estimated reading for display (25–250 BPM), or null. |
| `quality` | Use `ok` or `noisy` with actual values. Use `unavailable` for missing data and `invalid` for unusable values, with null for that whole channel. |

Include the keys for all four measurements even if a value is null. Each raw array with data must contain exactly 10 × its declared rate. Keep timestamps tied to capture. Slot start is the session start plus 10 seconds × sequence. If a raw channel is only partially captured, mark it unavailable and send null. The backend accepts new batches with end times up to 30 seconds ahead and up to seven days old. The payload limit is 128 KiB.

Suggested starting rates are 100 Hz PPG, 50 Hz acceleration, and 1 Hz temperature. Check the actual rates and sensor placement on your board and share them with ML.

## Add GSR if the board supports it

Scoring with the current ML service needs EDA. Ask the backend owner to enable `BACKEND_ENABLE_EDA=1` for an EDA-capable device. Add integer `rates.eda_hz` (1–32 Hz, start at 4 Hz), `quality.eda`, and `eda_us` with 10 × rate conductance samples in microsiemens (0–1000 µS) or null. Use calibrated conductance and share the conversion and electrode placement with ML. The backend also accepts uploads from devices without EDA.

## Check delivery

- `201` means the backend saved the batch. An exact retry returns `200` and the original receipt with `duplicate: true`.
- `409` means the sequence was reused with a different payload or session metadata changed. `422` means the request failed validation. Fix the request before retrying either.
- On a timeout, connection failure, `429`, or a server error, retry the same JSON with backoff and jitter. Honor `Retry-After` when supplied. Queue batches locally and keep their original sequences. The backend accepts out-of-order arrivals.

For a four-channel test, record 18 good batches (three minutes) in a resting session marked `calibration`. Share the session UUID with the backend owner, who runs calibration. Start a new `monitoring` session after calibration and send at least six consecutive batches. The dashboard can show sensor summaries as soon as the first batch arrives. See [architecture and data flow](architecture.md) and [backend setup](backend/README.md).

## Check the connection before uploading

1. Join the same private network as the backend laptop. From a PC on the ESP32's network, try `ping <backend-laptop-IP>`, then run the check below. A firewall can block ping while HTTP still works. On the ESP32, print its assigned Wi-Fi IP and the HTTP status or connection error in the serial log.
2. Get `/health` on the backend LAN URL. A response of `200` with `{"status":"ok"}` confirms the device can reach the API.
3. From the ESP32, send `GET /api/v1/devices/{device_id}/ping` with the same device bearer header used for uploads. This checks the device ID and token without writing a batch. `200` means both matched, `401` means missing or invalid token, `403` means wrong token role, and `404` means the device UUID did not match.

From a PC with the device ID and token set as `BACKEND_DEVICE_ID` and `BACKEND_DEVICE_TOKEN`, run this from the repo root. Use `py` instead of `python` on Windows if needed.

```sh
python -m backend.diagnose --backend http://192.168.1.50:8000 --role device
```

Replace the example address with the backend laptop's LAN URL. Share the HTTP status or connection error when asking for help. Keep the token out of serial logs and screenshots.
