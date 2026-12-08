# Architecture and data flow

```text
[ESP32 / relay]
       |
       | POST /api/v1/devices/{device_id}/batches (10 seconds)
       v
[Backend API] <--------> [SQLite: batches, windows, predictions]
       ^
       |
       | GET /api/v1/ml/windows and /api/v1/ml/windows/{window_id}
       | POST /api/v1/ml/predictions
       |
[Backend worker] <-----> [ML service: POST /calibrate, POST /predict]


[Streamlit dashboard] ----> [Backend API] ----> [SQLite]
                      GET /api/v1/devices/{device_id}/latest
```

1. The backend validates and stores each batch. Six consecutive batches from one session form a 60-second window.
2. The worker reads that window, asks ML for a stress score, and posts a prediction or skip reason back to the backend.
3. Streamlit reads the latest sensor summary and prediction from the backend. The reading can be newer than the prediction.

The backend owns SQLite. The ESP32 uses a device token, the worker uses an ML token, and Streamlit uses a dashboard user token.

The current model uses PPG, acceleration, temperature, and EDA. Calibration uses a separate three-minute resting capture. The backend still stores sensor batches when the worker skips scoring.
