# MDP wearable stress monitoring

The ESP32 sends sensor data to the backend. The backend stores it in SQLite, sends 60-second windows to the ML service, and gives the dashboard the latest readings and stress result.

| If you work on | Start here |
| --- | --- |
| ESP32 or Android relay | [ESP handoff](ESP_GUY.md) for the upload URL, JSON fields, and retries |
| Stress model and calibration | [ML handoff](ML_GUY.md) for the service inputs, outputs, and wearable validation |
| Dashboard | [Dashboard API](DASHBOARD.md) for fetching and displaying readings and results |
| Backend | [Backend setup](backend/README.md) for running and testing the API and worker |
| AI-assisted work | [AGENTS.md](AGENTS.md) for setup and team ownership rules |

Read [Basic working](basic_working.md) to follow one batch through the project. Use [Architecture](architecture.md) for the project legend, API endpoint guide, and file map.
