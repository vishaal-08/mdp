# MDP wearable backend

The backend and ML bridge are ready for an integration pilot. Three integration tests passed, including scoring with the existing ML service on synthetic data. Live wearable scoring still needs a real-device check.

- [ESP guy](ESP_GUY.md) — What to send, in what format, and how to test the upload.
- [ML guy](ML_GUY.md) — How to run the service, calibrate a user, and validate the model on wearable data.
- [Backend setup](backend/README.md) — Start Shadow, SQLite and the ML worker.

The ESP32 sends batches to Shadow. The worker reads stored windows, calls the ML service, and returns predictions to Shadow.
