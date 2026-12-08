"""Start and supervise the local MDP services."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from uuid import uuid4
import webbrowser

# Running the file directly puts scripts/, rather than the project root, on sys.path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx

from backend.start import load_settings

BACKEND_PORT = 8000
ML_PORT = 8001
DASHBOARD_PORT = 8501


def check_ports(ports):
    for name, port in zip(("Backend", "ML", "Dashboard"), ports):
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


def echo_service(name, pipe, output):
    with pipe:
        for line in pipe:
            output.write(line)
            output.flush()
            print(f"[{name}] {line.rstrip()}", flush=True)


def launch(stack, name, python, arguments, directory, environment, log_dir, verbose):
    path = log_dir / f"{name}.log"
    output = stack.enter_context(path.open("w", encoding="utf-8"))
    process = subprocess.Popen(
        [str(python), "-u", *arguments], cwd=directory, env=environment,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if verbose else output,
        stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
        start_new_session=os.name != "nt",
    )
    if verbose:
        reader = Thread(target=echo_service, args=(name, process.stdout, output), daemon=True)
        reader.start()
        stack.callback(reader.join, 5)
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


def monitor(client, services, backend_url, settings, demo=None):
    path = f"/api/v1/devices/{settings['BACKEND_DEVICE_ID']}/latest"
    headers = {"Authorization": "Bearer " + settings["BACKEND_USER_TOKEN"]}
    previous_status = None
    previous_prediction = None
    read_error = False
    next_sample = 0
    while True:
        for service in services:
            require_running(service)
        if demo and time.monotonic() >= next_sample:
            demo()
            next_sample = time.monotonic() + 15
        try:
            response = client.get(backend_url + path, headers=headers)
            response.raise_for_status()
            result = response.json()
            read_error = False
        except (httpx.HTTPError, ValueError):
            if not read_error:
                print(f"Could not check the latest reading. Retrying; see {services[-1][1]}.", flush=True)
                read_error = True
            time.sleep(3)
            continue

        status = result.get("data_status")
        if status != previous_status:
            messages = {
                "never_seen": "Waiting for ESP32 uploads...",
                "fresh": ("Receiving synthetic ESP32 readings." if demo else
                          "Receiving ESP32 readings. Open Live in the dashboard."),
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


def demo_settings(directory):
    return {
        "BACKEND_DEVICE_ID": str(uuid4()),
        "BACKEND_USER_ID": str(uuid4()),
        "BACKEND_DB": str(directory / "backend.sqlite3"),
        "BACKEND_WORKER_STATE": str(directory / "worker.json"),
        "BACKEND_SOURCE": "synthetic",
        "BACKEND_ENABLE_EDA": "1",
        **{f"BACKEND_{role}_TOKEN": secrets.token_urlsafe(32) for role in ("DEVICE", "ML", "USER")},
    }


def prepare_demo(stack, backend_url, ml_url, settings):
    from backend.demo import upload_capture
    from backend.worker import calibrate

    def client(base_url, role=None):
        headers = {"Authorization": "Bearer " + settings[f"BACKEND_{role}_TOKEN"]} if role else {}
        return stack.enter_context(httpx.Client(base_url=base_url, headers=headers, timeout=30, trust_env=False))

    device_id = settings["BACKEND_DEVICE_ID"]
    sender = client(backend_url + "/api/v1", "DEVICE")
    worker = client(backend_url + "/api/v1", "ML")
    ml = client(ml_url)
    session = upload_capture(sender, device_id, "calibration", 18)
    page = worker.get("/ml/windows", params={"purpose": "calibration", "session_id": session})
    page.raise_for_status()
    windows = sorted(page.json()["items"], key=lambda item: item["start_at"])
    result = calibrate(worker, ml, [windows[i]["window_id"] for i in (0, 6, 12)])
    if result.get("status") != "calibrated":
        raise RuntimeError("ML did not confirm the synthetic calibration.")
    print("Demo calibration complete. Synthetic batches will be sent every 15 seconds.", flush=True)
    return lambda: upload_capture(sender, device_id, "monitoring", 6)


def run(no_browser, verbose=False, demo=False, show_device_token=False):
    os.chdir(ROOT)
    ml_folder = ROOT / "ml"
    ml_python = ml_folder / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    if not (ml_folder / "models/global_stress_model.joblib").is_file() or not ml_python.is_file():
        raise RuntimeError("The ML checkout or its Python environment is missing. Run Windows setup again.")

    ports = (8100, 8101, 8511) if demo else (BACKEND_PORT, ML_PORT, DASHBOARD_PORT)
    check_ports(ports)
    backend_port, ml_port, dashboard_port = ports
    environment = {**os.environ, "PYTHONUTF8": "1"}
    backend_url = f"http://127.0.0.1:{backend_port}"
    ml_url = f"http://127.0.0.1:{ml_port}"
    dashboard_url = f"http://127.0.0.1:{dashboard_port}"
    log_dir = ROOT / "logs" / "demo" if demo else ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    with ExitStack() as stack, httpx.Client(timeout=2, trust_env=False) as client:
        if demo:
            data_dir = Path(stack.enter_context(TemporaryDirectory(prefix="mdp-demo-")))
            settings = demo_settings(data_dir)
            print("Demo mode: synthetic ESP32 data, real ML model, temporary SQLite database.", flush=True)
        else:
            data_dir = ROOT / "data"
            settings = load_settings(None)
            settings.setdefault("BACKEND_ENABLE_EDA", "1")
        backend_env = {**environment, **settings}
        bind = "127.0.0.1" if demo else "0.0.0.0"
        print("Starting backend...", flush=True)
        backend = launch(stack, "backend", sys.executable,
                         ["-m", "uvicorn", "backend.main:app", "--host", bind, "--port", str(backend_port)],
                         ROOT, backend_env, log_dir, verbose)
        wait_ready(backend, lambda: http_ready(client, backend_url + "/health", "ok"))

        print("Starting ML service...", flush=True)
        ml = launch(stack, "ml", ml_python,
                    ["-m", "uvicorn", "src.api:app", "--host", "127.0.0.1", "--port", str(ml_port)],
                    ml_folder, {**environment, "STRESS_USER_MODELS_DIR": str(data_dir / "ml-models")}, log_dir, verbose)
        wait_ready(ml, lambda: http_ready(client, ml_url + "/health", "ok"))
        feed_demo = prepare_demo(stack, backend_url, ml_url, settings) if demo else None

        print("Starting ML worker...", flush=True)
        worker = launch(stack, "worker", sys.executable, ["-m", "backend.worker"], ROOT,
                        {**backend_env, "BACKEND_URL": backend_url, "STRESS_ML_URL": ml_url}, log_dir, verbose)
        wait_ready(worker, lambda: "Connected to ML" in worker[1].read_text(encoding="utf-8"))
        print("Connected to ML", flush=True)

        print("Starting Streamlit dashboard...", flush=True)
        dashboard = launch(
            stack, "dashboard", sys.executable,
            ["-m", "streamlit", "run", "app.py", "--server.address", "127.0.0.1",
             "--server.port", str(dashboard_port), "--server.headless", "true"],
            ROOT / "dashboard", {**environment, "PHYSIOSENSE_BACKEND_URL": backend_url,
                                 "PHYSIOSENSE_BACKEND_TOKEN": settings["BACKEND_USER_TOKEN"],
                                 **({"PHYSIOSENSE_DB": str(data_dir / "dashboard.sqlite3")} if demo else {})},
            log_dir, verbose,
        )
        wait_ready(dashboard, lambda: http_ready(client, dashboard_url + "/_stcore/health"))
        print(f"Dashboard: {dashboard_url}", flush=True)
        if demo:
            print("Choose Explore demo, then Live, to see the real model's results on synthetic data.", flush=True)
        else:
            print(f"ESP32 backend URL: {settings['BACKEND_URL']}\nDevice ID: {settings['BACKEND_DEVICE_ID']}", flush=True)
            if show_device_token or not verbose:
                print(f"Device token: {settings['BACKEND_DEVICE_TOKEN']}", flush=True)
            else:
                print("Device token is saved as BACKEND_DEVICE_TOKEN in mdp/.env.", flush=True)
        print("Press Ctrl+C here to stop all services.", flush=True)
        if not no_browser:
            webbrowser.open(dashboard_url)
        monitor(client, (dashboard, worker, ml, backend), backend_url, settings, feed_demo)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="Start all services without opening a browser")
    parser.add_argument("--verbose", action="store_true", help="Show labeled service logs in this terminal")
    parser.add_argument("--demo", action="store_true", help="Use synthetic data with the real ML service")
    parser.add_argument("--show-device-token", action="store_true", help="Print the live device token when needed")
    args = parser.parse_args()
    try:
        run(args.no_browser, args.verbose, args.demo, args.show_device_token)
    except KeyboardInterrupt:
        print("MDP stopped.")
    except (httpx.HTTPError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"MDP could not run: {exc}\n")


if __name__ == "__main__":
    main()
