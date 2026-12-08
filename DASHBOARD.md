# Dashboard handoff

The [PhysioSense Streamlit dashboard](dashboard/README.md) supports demo data and live MDP snapshots.

Ask the backend owner for the base URL and dashboard user token. Fetch the device ID from `GET /api/v1/devices`, or use the provisioned ID. Both read endpoints use `Authorization: Bearer <user-token>`.

```sh
curl -fsS "$BASE/api/v1/devices" \
  -H "Authorization: Bearer $USER_TOKEN"

curl -fsS "$BASE/api/v1/devices/$DEVICE_ID/latest" \
  -H "Authorization: Bearer $USER_TOKEN"
```

Keep the token in the dashboard server's configuration and have that server call the API. Serve data to the browser through the dashboard's own authenticated route. The backend does not configure cross-origin browser access.

| Field in `/latest` | How to display it |
| --- | --- |
| `device` | Display the name. The `source` tells you whether the device is wearable or synthetic. |
| `data_status` | `never_seen` means no batch yet. `fresh` means the most recent capture ended within 30 seconds. `stale` means the last capture is older. |
| `last_received_at` | UTC time when the backend last accepted a new batch. This can differ from the latest capture time. |
| `latest_reading` | Has `heart_rate_bpm`, `skin_temp_c_mean`, `acc_magnitude_g_std`, channel `quality`, and capture times. A null measurement means it is unavailable for display. |
| `latest_prediction` | Shows the latest stored result and its 60-second capture interval. When `status` is `scored`, display the `label` and `stress_probability` (0 to 1). For `skipped`, display the `reason` in plain language. |

Both objects can be null at startup. Show an empty state while waiting for measurements or the first result. Display the reading and prediction times separately since the worker may still be processing the newer capture.

Skip reasons are `model_unavailable`, `missing_signal`, `low_signal_quality`, `high_motion`, and `calibration_required`. A skipped result has null scores. Poll the latest endpoint periodically, for example every 10 seconds. For a live dashboard, these endpoints provide a current snapshot. Historical charts, raw-signal downloads for the dashboard, and feedback would require additional API routes.
