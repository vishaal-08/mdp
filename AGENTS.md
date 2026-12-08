# Working on MDP

Before changing files, ask the user which part they own if they have yet to tell you. Treat backend, ESP32 or relay, ML, and dashboard as separate team responsibilities.

Change only the user's part. Shared handoff docs can be updated when requested and must describe the actual interface. If a change to another teammate's part is essential, explain the interface problem and explicitly ask the user to inform the teammate who owns it. Leave that teammate's code untouched.

## Backend setup

1. Read [README.md](README.md), [architecture.md](architecture.md), and the relevant team handoff.
2. From the repository root, create and activate an isolated Python environment. Use a Python version supported by both projects when running the upstream integration test.

   ```sh
   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -r backend/requirements.txt pytest
   python -m pytest -q backend/tests
   ```

3. For a running API and worker, follow [backend/README.md](backend/README.md). Use a separate database and credentials for synthetic uploads.
4. For the real ML service test, use the separate ML checkout described in [backend/README.md](backend/README.md#start-the-ml-service-and-worker), install its dependencies in the test environment, and set `STRESS_ML_TEST_REPO` to that checkout before running pytest. Without it, pytest skips the upstream integration test.
5. Keep bearer tokens, local databases, and worker checkpoint files out of commits. Review the changed files and report which tests ran.

## Debug with the team

1. Start the backend with `py backend/start.py --debug` on Windows or `python backend/start.py --debug` on Linux. Start the worker separately with `python -m backend.worker --debug`.
2. Run `python -m backend.diagnose --backend http://127.0.0.1:8000 --role ml --ml http://127.0.0.1:8001` from the worker host. The checker reads existing settings and makes read-only requests. Replace URLs with the addresses used by the actual clients. Use `py` on Windows if needed.
3. For ESP or relay issues, compare health from the backend laptop and the ESP network, then use the authenticated device ping. For dashboard issues, check with `--role user`. For ML issues, confirm the upstream `/health` and check the worker log for the failing window. See the [ESP handoff](ESP_GUY.md) and [backend troubleshooting guide](backend/README.md#find-where-a-request-failed).
4. Report the failing stage, HTTP status or connection error, and relevant session or window ID. Leave credentials and raw sensor samples out of shared logs. If the failure belongs to a teammate's component, ask the user to pass the findings to that teammate.
