# Basic working

1. The ESP32 records 10 seconds of sensor data and posts a batch with its session ID and sequence number. It can repeat the same upload after a timeout without creating another row.
2. The backend validates the batch and saves the original values in SQLite. Once six consecutive batches exist in the same session, it creates a 60-second window. After that, each new consecutive batch can create another window starting 10 seconds later.
3. The backend worker fetches the window and sends the raw signals and sample rates to the ML service. With usable inputs and an existing baseline, ML returns a stress probability and a motion flag. The worker sends a scored prediction or a skip reason back to the backend.
4. The backend stores the result alongside its window. The dashboard gets the latest sensor summary and latest prediction from the same API response. Their timestamps can differ because scoring happens after upload.

The backend owner provisions credentials, runs the API and worker, and maintains SQLite and the dashboard API. The ESP teammate owns capture, timing, and delivery. The ML teammate owns calibration and stress scoring. The dashboard teammate owns presentation.

A three-channel wearable can upload and display sensor summaries. With good PPG, acceleration, and temperature but no configured EDA channel, the worker records `model_unavailable`. Scoring with the current model requires usable PPG, acceleration, temperature, and EDA, plus a baseline from a three-minute resting capture. Calibrate before processing monitoring windows.
