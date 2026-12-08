# Run the backend and ML together

I’ve tested our backend with your existing ML API and bundled model. The two codebases already match for calibration and prediction, so we can keep them in separate folders and run them as separate services. The software test uses synthetic data and needs no ESP32.

## 1. Start ML from your checkout

Clone [`stress-ml-pipeline`](https://github.com/kshitij-glitch/stress-ml-pipeline) alongside `mdp` or into its ignored `ml/` folder. From the ML folder, create its own Python environment and start the service. This PowerShell example uses Python 3.11, which we used for the integration test.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 8001
```

On Linux, use `python3.11` to create the environment and `.venv/bin/python` to run pip and Uvicorn. The service uses the bundled model by default. Check `http://127.0.0.1:8001/health` to confirm it can load the model. If you run ML on another machine, send me the private URL that my worker can reach.

## 2. Start the backend and worker from our checkout

From `mdp`, start the backend in one terminal and the worker in another:

```powershell
py backend/start.py
```

```powershell
py backend/start.py --worker --ml-url http://127.0.0.1:8001
```

Use `python` in place of `py` on Linux. The worker prints **Connected to ML** after it verifies backend access and the ML health check. You can start ML after the worker and watch for that line. Use the private ML URL in the worker command if ML runs on a different machine.

## Try a software-only prediction

With the ML server running, use this from `mdp`:

```powershell
py backend/start.py --demo --ml-url http://127.0.0.1:8001
```

It sends synthetic calibration and monitoring data, then prints the dashboard response. For demo runs, point `STRESS_USER_MODELS_DIR` on the ML server at a separate writable folder for the synthetic baseline. See the [backend guide](backend/README.md) for calibration, diagnostics, and live runs.
