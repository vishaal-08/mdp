"""Start and supervise the local MDP services."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import webbrowser

# Running the file directly puts scripts/, rather than the project root, on sys.path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx

from backend.start import load_settings

BACKEND_PORT = 8000
ML_PORT = 8001
DASHBOARD_PORT = 8501


def check_ports():
    for name, port in (("Backend", BACKEND_PORT), ("ML", ML_PORT), ("Dashboard", DASHBOARD_PORT)):
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"{name} port {port} is already in use. Close the other service and try again.")


def stop_process(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            process.send_signal(signal.CTRL_BREAK_EVENT)
            process.wait(timeout=5)
            return
        except (OSError, subprocess.TimeoutExpired):
            if process.poll() is not None:
                return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def launch(stack, name, python, arguments, directory, environment, log_dir):
    path = log_dir / f"{name}.log"
    with path.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [str(python), "-u", *arguments], cwd=directory, env=environment,
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
            start_new_session=os.name != "nt",
        )
    stack.callback(stop_process, process)
    return process, path


def require_running(service):
    process, path = service
    if process.poll() is not None:
        raise RuntimeError(f"{path.stem} stopped (exit code {process.returncode}). See {path}")


def wait_ready(service, check):
    deadline = time.monotonic() + 75
    status = ""
    while time.monotonic() < deadline:
        require_running(service)
        try:
            if check():
                require_running(service)
                return
        except httpx.HTTPStatusError as exc:
            status = f" Last HTTP status: {exc.response.status_code}."
        except (httpx.RequestError, ValueError):
            pass
        time.sleep(0.5)
    path = service[1]
    raise RuntimeError(f"{path.stem} did not become ready.{status} See {path}")


def http_ready(client, url, expected=None):
    response = client.get(url)
    response.raise_for_status()
    return response.json().get("status") == expected if expected else True


def monitor(client, services, backend_url, settings):
    path = f"/api/v1/devices/{settings['BACKEND_DEVICE_ID']}/latest"
    headers = {"Authorization": "Bearer " + settings["BACKEND_USER_TOKEN"]}
    previous_status = None
    previous_prediction = None
    read_error = False
    while True:
        for service in services:
            require_running(service)
        try:
            response = client.get(backend_url + path, headers=headers)
            response.raise_for_status()
            result = response.json()
            read_error = False
        except (httpx.HTTPError, ValueError):
            if not read_error:
                print("Could not check the latest reading. Retrying; see logs/backend.log.", flush=True)
                read_error = True
            time.sleep(3)
            continue

        status = result.get("data_status")
        if status != previous_status:
            messages = {
                "never_seen": "Waiting for ESP32 uploads...",
                "fresh": "Receiving ESP32 readings. Open Live in the dashboard.",
                "stale": "Waiting for new ESP32 uploads. The last reading is stale.",
            }
            if status in messages:
                print(messages[status], flush=True)
            previous_status = status

        prediction = result.get("latest_prediction") or {}
        prediction_state = (prediction.get("status"), prediction.get("reason"))
        if prediction.get("prediction_id") and prediction_state != previous_prediction:
            if prediction.get("status") == "skipped":
                print(f"ML skipped a window: {prediction.get('reason')}", flush=True)
            elif prediction.get("status") == "scored":
                print("ML prediction received. See Live in the dashboard.", flush=True)
            previous_prediction = prediction_state
        time.sleep(3)


def run(no_browser):
    os.chdir(ROOT)
    ml_folder = ROOT / "ml"
    ml_python = ml_folder / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    if not (ml_folder / "models/global_stress_model.joblib").is_file() or not ml_python.is_file():
        raise RuntimeError("The ML checkout or its Python environment is missing. Run Windows setup again.")

    check_ports()
    settings = load_settings(None)
    settings.setdefault("BACKEND_ENABLE_EDA", "1")
    environment = {**os.environ, "PYTHONUTF8": "1"}
    backend_env = {**environment, **settings}
    backend_url = f"http://127.0.0.1:{BACKEND_PORT}"
    ml_url = f"http://127.0.0.1:{ML_PORT}"
    dashboard_url = f"http://127.0.0.1:{DASHBOARD_PORT}"
    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)

    with ExitStack() as stack, httpx.Client(timeout=2, trust_env=False) as client:
        print("Starting backend...", flush=True)
        backend = launch(stack, "backend", sys.executable,
                         ["-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", str(BACKEND_PORT)],
                         ROOT, backend_env, log_dir)
        wait_ready(backend, lambda: http_ready(client, backend_url + "/health", "ok"))

        print("Starting ML service...", flush=True)
        ml = launch(stack, "ml", ml_python,
                    ["-m", "uvicorn", "src.api:app", "--host", "127.0.0.1", "--port", str(ML_PORT)],
                    ml_folder, {**environment, "STRESS_USER_MODELS_DIR": str(ROOT / "data" / "ml-models")}, log_dir)
        wait_ready(ml, lambda: http_ready(client, ml_url + "/health", "ok"))

        print("Starting ML worker...", flush=True)
        worker = launch(stack, "worker", sys.executable, ["-m", "backend.worker"], ROOT,
                        {**backend_env, "BACKEND_URL": backend_url, "STRESS_ML_URL": ml_url}, log_dir)
        wait_ready(worker, lambda: "Connected to ML" in worker[1].read_text(encoding="utf-8"))
        print("Connected to ML", flush=True)

        print("Starting Streamlit dashboard...", flush=True)
        dashboard = launch(
            stack, "dashboard", sys.executable,
            ["-m", "streamlit", "run", "app.py", "--server.address", "127.0.0.1",
             "--server.port", str(DASHBOARD_PORT), "--server.headless", "true"],
            ROOT / "dashboard", {**environment, "PHYSIOSENSE_BACKEND_URL": backend_url,
                                 "PHYSIOSENSE_BACKEND_TOKEN": settings["BACKEND_USER_TOKEN"]}, log_dir,
        )
        wait_ready(dashboard, lambda: http_ready(client, dashboard_url + "/_stcore/health"))
        print(f"Dashboard: {dashboard_url}\nESP32 backend URL: {settings['BACKEND_URL']}\n"
              f"Device ID: {settings['BACKEND_DEVICE_ID']}\nDevice token: {settings['BACKEND_DEVICE_TOKEN']}\n"
              "Keep the device token private. Press Ctrl+C here to stop all services.", flush=True)
        if not no_browser:
            webbrowser.open(dashboard_url)
        monitor(client, (dashboard, worker, ml, backend), backend_url, settings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="Start all services without opening a browser")
    args = parser.parse_args()
    try:
        run(args.no_browser)
    except KeyboardInterrupt:
        print("MDP stopped.")
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"MDP could not run: {exc}\n")


if __name__ == "__main__":
    main()
