# Working on MDP

Before changing files, ask the user which part they own if they have yet to tell you. Treat backend, ESP32 or relay, ML, and dashboard as separate team responsibilities.

Change only the user's part. Shared handoff docs can be updated when requested and must describe the actual interface. If a change to another teammate's part is essential, explain the interface problem and explicitly ask the user to inform the teammate who owns it. Leave that teammate's code untouched.

## Backend setup

1. Read [README.md](README.md), [basic_working.md](basic_working.md), and the relevant team handoff.
2. From the repository root, create and activate an isolated Python environment. Use a Python version supported by both projects when running the upstream integration test.

   ```sh
   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -r backend/requirements.txt pytest
   python -m pytest -q backend/tests
   ```

3. For a running API and worker, follow [backend/README.md](backend/README.md). Use a separate database and credentials for synthetic uploads.
4. For the real ML service test, use a separate checkout at the commit in [ML_GUY.md](ML_GUY.md), install its dependencies in the test environment, and set `STRESS_ML_TEST_REPO` to that checkout before running pytest. Without it, pytest skips the upstream integration test.
5. Keep bearer tokens, local databases, and worker checkpoint files out of commits. Review the changed files and report which tests ran.
