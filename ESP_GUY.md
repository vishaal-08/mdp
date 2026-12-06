# ESP guy handoff

Your job is to collect four synchronized sensor streams and push one batch every 10 seconds. Use direct Wi-Fi first. Android can relay the same payload later. The sender posts one immutable 10-second batch to `POST /api/v1/devices/{device_id}/batches` with `Authorization: Bearer <device-token>` and `Content-Type: application/json`. An Android gateway may relay records from the ESP32 with the same device identity, capture clock and sequence. Use HTTPS outside localhost. The backend provisions the device UUID, its assigned user, source and token. The sender never supplies a user ID. A gateway credential is scoped to one registered device.

| Request field | Type and meaning |
| --- | --- |
| `session_id` | Sender-generated UUID v4 identifying a continuous capture run. Generate a new one after reboot, clock re-anchor, rate or purpose change. |
| `session_started_at` | RFC 3339 UTC capture anchor, milliseconds supported. Synchronize via SNTP or Android before starting; buffer locally or start a new anchored session when sync becomes available. |
| `purpose` | `monitoring` or `calibration`. Mark calibration only during a deliberately started resting capture. |
| `source` | `wearable` or `synthetic`. Must match the provisioned device and test/live environment. |
| `sequence` | Zero-based integer slot number. Advance by one every 10 seconds even if a batch is lost. Persist queued payloads and never renumber on retries. |
| `rates` | Integer sampling rates `ppg_hz`, `acc_hz`, `temp_hz`. Repeat these and the session metadata verbatim on every batch. |
| `ppg_ir_counts` | MAX30102 raw IR ADC counts, unsigned 18-bit integers. Retain FIFO order and record the effective output rate after any sample averaging. No SpO₂ or red channel is needed for this contract. |
| `acc_g` | Ordered triples `[x,y,z]` in g including gravity, calibrated to the configured MPU6050 full-scale range. Keep orientation and axis order stable within a device configuration. No gyroscope upload in v1. |
| `skin_temp_c` | Ordered skin temperature samples in degrees Celsius. For MLX90614 use object temperature, not ambient; for DS18B20 use the contact sensor reading. Record sensor type and placement during provisioning. |
| `heart_rate_bpm` | Nullable processed display measurement in beats/min, one representative estimate for the batch. This scalar is optional as a measurement and cannot replace PPG for the existing ML feature extraction. |
| `quality` | Object with a status for each of `ppg`, `acc`, `temp`, `heart_rate`. |

All keys are required, including nullable measurements. `ok` and `noisy` require actual, in-range values; `unavailable` and `invalid` require null. Use `noisy` for complete but suspect data and preserve it for inspection. Use `invalid` for clipped/out-of-range or malformed acquisition and `unavailable` for missing or unsupported data. A partial raw channel is `unavailable` for the whole batch in v1. Never pad, substitute zero, or synthesize a value to fill a gap. Send an all-null batch if acquisition fails but the capture clock remains valid.

Slot start = session anchor + sequence × 10 seconds. End is exclusive. Sample index `i` within a channel is nominally at slot start + i / channel rate. Each non-null array must have exactly rate × 10 entries. Timestamp by capture time, not upload time. If FIFO scheduling causes a dropout or timing discontinuity, mark the full affected channel unavailable and start a new session on clock re-anchor. The backend rejects batch ends more than 30 seconds ahead of its clock. It accepts historical uploads within 7 days; older batches receive 422.

### Proposed hardware profile

Start with PPG at **100 Hz** (1,000 samples per batch), ACC at **50 Hz** (500 XYZ triples), MLX90614 object temperature at **1 Hz** (10 values), and GSR at **4 Hz** (40 values in µS). Upload every **10 seconds**. Confirm the effective rates on the actual board and send those measured rates as the declared integer capture rates after agreeing on them with ML. These are proposed capture settings, pending a bench check. The teammate’s WESAD reference uses 64 Hz BVP, 32 Hz ACC, 4 Hz temperature and 4 Hz EDA. The backend accepts declared rates within OpenAPI bounds and does not resample. Confirm effective FIFO rate, clipping/contact flags, accelerometer scale, clock alignment and temperature placement with firmware. Confirm supported device rates, signal mapping and any resampling with ML. A 60-second prospective window at the proposed profile contains 6,000 PPG, 3,000 XYZ and 60 temperature samples.

### Request and receipt

Complete legacy-free synthetic example with only display heart rate available. A complete synthetic waveform batch generator is in the [bridge integration test](backend/tests/test_bridge.py).
```json
{
  "session_id": "00000000-0000-4000-8000-000000000003",
  "session_started_at": "2026-01-01T12:00:00Z",
  "purpose": "monitoring",
  "source": "synthetic",
  "sequence": 5,
  "rates": {
    "ppg_hz": 100,
    "acc_hz": 50,
    "temp_hz": 1
  },
  "quality": {
    "ppg": "unavailable",
    "acc": "unavailable",
    "temp": "unavailable",
    "heart_rate": "ok"
  },
  "ppg_ir_counts": null,
  "acc_g": null,
  "skin_temp_c": null,
  "heart_rate_bpm": 72
}
```

`201 Created`
```json
{
  "batch_id": "00000000-0000-4000-8000-000000000004",
  "session_id": "00000000-0000-4000-8000-000000000003",
  "sequence": 5,
  "received_at": "2026-01-01T12:01:01Z",
  "duplicate": false
}
```

An exact retry returns `200 OK`, the original receipt identifiers and timestamp, and `duplicate: true`. Deduplication key is device + session + sequence. A different semantic payload for that key or a conflicting session definition returns `409`. The server accepts out-of-order arrival. A timeout after commit can be recovered by replaying the same body.

Save the request above as `batch.json` and use a provisioned synthetic device in the test environment. For a manual replay, use a new session UUID and a current UTC anchor at least 60 seconds in the past. Set `$BASE` to the backend’s ESP-reachable URL and `$DEVICE_ID` to the provisioned UUID. The ESP32 uses the server’s network address. `127.0.0.1` on the ESP32 refers to the ESP32 itself.
```sh
curl -i -X POST "$BASE/api/v1/devices/$DEVICE_ID/batches"   -H "Authorization: Bearer $DEVICE_TOKEN"   -H 'Content-Type: application/json' --data-binary @batch.json
```
Retry connection failures, timeouts, 429 and 5xx with capped exponential backoff and jitter, honoring `Retry-After` when provided. Persist a bounded FIFO queue across reconnects, keep original sequences, and surface dropped slots locally. Stop retrying 400/403/404/409/413/422; for 401 repair provisioning before replay. First integration checks are POST twice (201 then 200), alter one value and replay (409), truncate a raw array (422), and present a token for another device (404). Maximum request body is 128 KiB.

Shadow reference only. Its [main_realtime.c](https://github.com/ashiduDissanayake/Shadow/blob/307a2dd/shadow-firmware/main/main_realtime.c) performs on-device extraction and BLE, with GSR and mock temperature. This HTTP sender contract is proposed for the college hardware.

### GSR and the four-channel profile

Ask the backend owner to set `SHADOW_ENABLE_EDA=1` before uploading from our GSR-equipped wearable. Add these three fields to every batch in a four-channel session:

| Field | What to send |
| --- | --- |
| `rates.eda_hz` | Integer sample rate. Start at 4 Hz. |
| `quality.eda` | `ok`, `noisy`, `unavailable` or `invalid`. |
| `eda_us` | Exactly 10 × declared rate readings in microsiemens, or null for unavailable or invalid data. |

Verify the GSR module’s analog output is within the ESP32-S3 ADC input range, and calibrate the conversion from the module’s readings to conductance before sending `eda_us`. Keep the electrodes in a consistent placement. Record the module, electrode placement and conversion used so ML can validate the signal. If electrode contact is lost, mark the channel unavailable instead of padding it. The [bridge runbook](backend/README.md) describes the currently implemented routes.

### What to deliver

1. Ask the backend owner for the ESP-reachable base URL, device UUID and device token. Give the ML teammate the actual sampling rates and sensor settings. Keep the device token out of source control.
2. Run a **three-minute resting capture** with one session UUID, `purpose: "calibration"`, and 18 consecutive batches beginning at sequence 0. Keep all four raw channels available for the resting capture.
3. Start a **new monitoring session** after calibration. Send six consecutive full monitoring batches and tell the backend owner the session UUID. They can verify the stored 60-second window and prediction in Shadow.
4. Disconnect Wi-Fi briefly, reconnect and confirm queued batches retain their original sequence and timestamps. Test an exact retry and a GSR contact gap. A valid upload with a missing channel should still be stored. If the worker abstains, the backend should show a skip.
