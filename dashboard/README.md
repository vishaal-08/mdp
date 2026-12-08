# PhysioSense dashboard

Run the dashboard from the `dashboard` folder. Python 3.11 was used for verification.

```powershell
cd dashboard
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

On Linux, create the environment with `python3.11 -m venv .venv`, then use `.venv/bin/python` for the pip and Streamlit commands.

Open `http://127.0.0.1:8501` and choose **Explore demo** to try all sensor channels and scenarios without a backend. Create a dashboard account if you want to keep a private history and feedback log between browser sessions. The dashboard stores accounts in its own SQLite file and supplies a recovery code during registration. Sign-in lasts for the Streamlit session.

## Connect to MDP

On the same computer, start the backend once from the project root with `py backend/start.py` on Windows or `python backend/start.py` on Linux. In a second terminal, run `start.py` from the dashboard folder using the dashboard Python environment:

```powershell
.\.venv\Scripts\python.exe start.py
```

On Linux, run `.venv/bin/python start.py`. The launcher reads the user token from the backend's local `.env` and connects to `http://127.0.0.1:8000`. Sign in to start in Live mode, or choose Explore demo and switch to Live when ready.

For a backend on a different computer, use the connection settings:

1. Start the MDP backend, then open **Backend connection** in PhysioSense.
2. Select **MDP** and enter the backend URL and **dashboard user token**. Leave Device ID blank to discover the configured device automatically. Switch to **Live**.
3. An upload produces a reading. An ML worker result produces a state or a skip reason. Live mode polls every ten seconds while Overview, Sensor stream, or Baseline is open. Capture and prediction times are shown separately.

The MDP API currently serves the latest snapshot. PhysioSense builds a local history from the readings it observes and keeps MDP feedback in its local log. The device backend supplies skin conductance quality but no latest conductance value. That channel shows a dash when a value is unavailable. Dashboard baseline comparison is independent of the ML calibration workflow.

The dashboard reads SQLite-backed results through the backend API. The backend owns the database. For a trusted local setup, set `PHYSIOSENSE_BACKEND_URL` and `PHYSIOSENSE_BACKEND_TOKEN` in the Streamlit server environment. Signed-in users then open in Live mode, and the saved dashboard token stays server-side. The token is only reused for the configured MDP URL. Keep this mode on the default loopback address or behind your own access control.

Use **Legacy** in Backend connection for the original `GET /api/latest` and `POST /api/feedback` service. A failed feedback upload stays in the local queue, where it can be retried. Demo and current MDP feedback are saved locally. CSV exports and downloadable print reports are available under History.

Dashboard storage defaults to `dashboard/physiosense.sqlite3`. Set `PHYSIOSENSE_DB` to use a separate local database. Set `PHYSIOSENSE_BACKEND_URL` to prefill a deployment’s backend address and `PHYSIOSENSE_INVITE_CODE` to require an invite for registration. Backend credentials entered in the connection form stay in the current Streamlit session. The default launch binds to loopback for local pilot use.
