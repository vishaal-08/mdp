"""Run the upload-to-dashboard flow with synthetic sensor data."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx

from .main import create_app, timestamp
from .worker import calibrate, process_next


def upload_capture(client, device_id, purpose, count):
    anchor = datetime.now(timezone.utc) - timedelta(seconds=count * 10 + 2)
    template = {
        "session_id": str(uuid4()),
        "session_started_at": timestamp(anchor),
        "purpose": purpose,
        "source": "synthetic",
        "rates": {"ppg_hz": 64, "acc_hz": 32, "temp_hz": 4, "eda_hz": 4},
        "quality": dict.fromkeys(("ppg", "acc", "temp", "eda", "heart_rate"), "ok"),
        "ppg_ir_counts": [round(50000 + 1500 * math.sin(i * math.tau * 1.2 / 64)) for i in range(640)],
        "acc_g": [[0, 0, 1]] * 320,
        "skin_temp_c": [32.5] * 40,
        "eda_us": [1.0] * 40,
        "heart_rate_bpm": 72,
    }
    for sequence in range(count):
        response = client.post(f"/devices/{device_id}/batches", json=dict(template, sequence=sequence))
        response.raise_for_status()
    return template["session_id"]


def mock_prediction(request):
    if request.method != "POST" or request.url.path != "/predict":
        return httpx.Response(404)
    return httpx.Response(200, json={"windows": [
        {"start_sec": 0, "end_sec": 60, "stress_prob": 0.72, "is_high_motion": False}
    ]})


def run_demo(ml_url):
    device_id = str(uuid4())
    settings = {
        "BACKEND_DEVICE_ID": device_id,
        "BACKEND_USER_ID": str(uuid4()),
        "BACKEND_SOURCE": "synthetic",
        "BACKEND_ENABLE_EDA": "1",
        **{f"BACKEND_{role}_TOKEN": secrets.token_urlsafe(32) for role in ("DEVICE", "ML", "USER")},
    }
    transport = None if ml_url else httpx.MockTransport(mock_prediction)
    version = "synthetic-ml-demo" if ml_url else "mock-demo-v1"
    with TemporaryDirectory(prefix="mdp-demo-") as directory:
        root = Path(directory)
        with (
            TestClient(create_app(root / "demo.sqlite3", settings=settings),
                       base_url="http://backend-demo/api/v1") as backend,
            httpx.Client(base_url=ml_url or "http://ml-demo", timeout=30, transport=transport) as ml,
        ):
            backend.headers["Authorization"] = "Bearer " + settings["BACKEND_DEVICE_TOKEN"]
            if ml_url:
                session = upload_capture(backend, device_id, "calibration", 18)

            backend.headers["Authorization"] = "Bearer " + settings["BACKEND_ML_TOKEN"]
            if ml_url:
                page = backend.get("/ml/windows", params={"purpose": "calibration", "session_id": session})
                page.raise_for_status()
                windows = sorted(page.json()["items"], key=lambda item: item["start_at"])
                calibration = calibrate(backend, ml, [windows[i]["window_id"] for i in (0, 6, 12)])
                if calibration.get("status") != "calibrated":
                    raise ValueError("ML service did not confirm calibration")

            backend.headers["Authorization"] = "Bearer " + settings["BACKEND_DEVICE_TOKEN"]
            upload_capture(backend, device_id, "monitoring", 6)
            backend.headers["Authorization"] = "Bearer " + settings["BACKEND_ML_TOKEN"]
            if not process_next(backend, ml, root / "worker.json", version, 0.5):
                raise ValueError("No monitoring window was available for scoring")

            backend.headers["Authorization"] = "Bearer " + settings["BACKEND_USER_TOKEN"]
            response = backend.get(f"/devices/{device_id}/latest")
            response.raise_for_status()
            return {"demo_mode": "upstream_ml" if ml_url else "mock_ml", **response.json()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ml-url", help="Use a running ML service and calibrate a synthetic user")
    args = parser.parse_args()
    try:
        snapshot = run_demo(args.ml_url)
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        parser.exit(1, f"Demo failed: {exc}\n")
    print(json.dumps(snapshot, indent=2))
    prediction = snapshot["latest_prediction"]
    return 0 if prediction and prediction["status"] == "scored" else 1


if __name__ == "__main__":
    raise SystemExit(main())
