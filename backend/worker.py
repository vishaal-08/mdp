"""Bridge stored backend windows to the teammate's existing FastAPI service."""
import argparse
import json
import logging
import math
import os
import time
from pathlib import Path

import httpx

from .main import timestamp

logger = logging.getLogger(__name__)

CHANNELS = {
    "BVP": ("ppg", "ppg_ir_counts", "ppg_hz"),
    "ACC": ("acc", "acc_g", "acc_hz"),
    "TEMP": ("temp", "skin_temp_c", "temp_hz"),
    "EDA": ("eda", "eda_us", "eda_hz"),
}


def prepare(batches):
    if not batches:
        raise ValueError("No batches")
    rates = batches[0]["rates"]
    signals = {"sampling_rates": {}}
    for name, (quality, field, rate) in CHANNELS.items():
        if rate not in rates:
            return None, "model_unavailable"
        signals["sampling_rates"][name] = rates[rate]
        if any(batch.get(field) is None for batch in batches):
            return None, "missing_signal"
        if any(batch["quality"].get(quality) != "ok" for batch in batches):
            return None, "low_signal_quality"
        signals[name] = [sample for batch in batches for sample in batch[field]]
    return signals, None


def request_json(client, method, path, *, service="backend", **kwargs):
    try:
        response = client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("%s request failed method=%s path=%s status=%s",
                       service, method, path, exc.response.status_code)
        raise
    except (httpx.RequestError, ValueError) as exc:
        logger.warning("%s request failed method=%s path=%s error=%s",
                       service, method, path, type(exc).__name__)
        raise


def missing_baseline(response):
    if response.status_code != 404:
        return False
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and str(body.get("detail", "")).startswith("No calibrated baseline found")


def prediction_for(detail, ml, version, threshold):
    window = detail["window"]
    signals, reason = prepare(detail["batches"])
    scores = dict(label=None, stress_probability=None, confidence=None, decision_threshold=None)
    if signals is not None:
        response = ml.post("/predict", json={
            "user_id": window["user_id"], "signals": signals,
            "threshold": threshold, "rolling_ema_alpha": 0.0,
        })
        if missing_baseline(response):
            reason = "calibration_required"
        else:
            response.raise_for_status()
            rows = response.json()["windows"]
            if len(rows) != 1 or (rows[0]["start_sec"], rows[0]["end_sec"]) != (0, 60):
                raise ValueError("The upstream model must return one 60-second result per backend window")
            row = rows[0]
            prob = row["stress_prob"]
            if type(prob) not in (int, float) or not math.isfinite(prob) or not 0 <= prob <= 1:
                raise ValueError("Invalid upstream probability")
            if not isinstance(row["is_high_motion"], bool):
                raise ValueError("Invalid upstream motion flag")
            if row["is_high_motion"]:
                reason = "high_motion"
            else:
                stress = prob >= threshold
                scores.update(label="stress" if stress else "non_stress", stress_probability=prob,
                              confidence=prob if stress else 1 - prob, decision_threshold=threshold)
    return dict(scores, window_id=window["window_id"], model_version=version,
                status="skipped" if reason else "scored", reason=reason, predicted_at=timestamp())


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(path.name + ".tmp")
    with scratch.open("w", encoding="utf-8") as handle:
        json.dump(state, handle)
        handle.flush()
        os.fsync(handle.fileno())
    scratch.replace(path)


def process_next(backend, ml, path, version, threshold):
    state = json.loads(path.read_text()) if path.exists() else {}
    if state.get("version", version) != version:
        raise ValueError("Use a separate checkpoint for each model version")
    if state.get("threshold", threshold) != threshold:
        raise ValueError("Use a new model version and checkpoint when changing the threshold")
    if "pending" not in state:
        params = {"purpose": "monitoring", "limit": 1}
        if state.get("cursor"):
            params["cursor"] = state["cursor"]
        page = request_json(backend, "GET", "/ml/windows", params=params)
        if not page["items"]:
            logger.debug("No new monitoring windows")
            return False
        window_id = page["items"][0]["window_id"]
        logger.info("Processing window_id=%s model_version=%s", window_id, version)
        detail = request_json(backend, "GET", f"/ml/windows/{window_id}")
        try:
            prediction = prediction_for(detail, ml, version, threshold)
        except httpx.HTTPStatusError as exc:
            logger.warning("ML prediction request failed window_id=%s status=%s", window_id, exc.response.status_code)
            raise
        except (httpx.RequestError, ValueError, KeyError, TypeError) as exc:
            logger.warning("ML prediction failed window_id=%s error=%s", window_id, type(exc).__name__)
            raise
        state.update(version=version, threshold=threshold, next_cursor=page["next_cursor"],
                     pending=prediction)
        save_state(path, state)
    pending = state["pending"]
    request_json(backend, "POST", "/ml/predictions", json=pending)
    save_state(path, {"version": version, "threshold": threshold, "cursor": state["next_cursor"]})
    logger.info("Result submitted window_id=%s status=%s reason=%s",
                pending["window_id"], pending["status"], pending["reason"])
    return True


def calibrate(backend, ml, window_ids):
    if len(window_ids) != 3 or len(set(window_ids)) != 3:
        raise ValueError("Use three distinct calibration windows")
    details = [request_json(backend, "GET", f"/ml/windows/{window_id}") for window_id in window_ids]
    details.sort(key=lambda detail: detail["window"]["start_at"])
    windows = [detail["window"] for detail in details]
    if (len({w["session_id"] for w in windows}) != 1
            or any(w["purpose"] != "calibration" for w in windows)
            or any(a["end_at"] != b["start_at"] for a, b in zip(windows, windows[1:]))):
        raise ValueError("Use three consecutive non-overlapping resting windows from one session")
    signals, reason = prepare([batch for detail in details for batch in detail["batches"]])
    if reason:
        raise ValueError(f"Calibration data unavailable: {reason}")
    logger.info("Calibrating session_id=%s", windows[0]["session_id"])
    return request_json(ml, "POST", "/calibrate", service="ML",
                        json={"user_id": windows[0]["user_id"], "signals": signals})


def connection_problem(backend, ml):
    service = "Backend"
    try:
        backend.get("/ml/windows", params={"limit": 1}, timeout=3).raise_for_status()
        service = "ML"
        response = ml.get("/health", timeout=3)
        response.raise_for_status()
        health = response.json()
        if not isinstance(health, dict) or health.get("status") != "ok":
            return "ML health check did not report ready"
    except httpx.HTTPStatusError as exc:
        return f"{service} connection check returned HTTP {exc.response.status_code}"
    except httpx.RequestError as exc:
        return f"{service} not connected ({type(exc).__name__})"
    except ValueError:
        return "ML health check returned invalid JSON"
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Drain the current monitoring backlog and exit")
    parser.add_argument("--calibrate", nargs=3, metavar="WINDOW_ID")
    parser.add_argument("--debug", action="store_true", help="Show polling details")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.debug:
        logger.setLevel(logging.DEBUG)
    version = os.environ.get("BACKEND_MODEL_VERSION", "stress-ml-67e4226-v1")
    threshold = float(os.environ.get("BACKEND_ML_THRESHOLD", "0.5"))
    if not 0 <= threshold <= 1:
        parser.error("BACKEND_ML_THRESHOLD must be in [0,1]")
    path = Path(os.environ.get("BACKEND_WORKER_STATE", "backend-worker.json"))
    with (
        httpx.Client(base_url=os.environ.get("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/v1",
                     headers={"Authorization": "Bearer " + os.environ["BACKEND_ML_TOKEN"]}, timeout=20) as backend,
        httpx.Client(base_url=os.environ.get("STRESS_ML_URL", "http://127.0.0.1:8001"), timeout=30) as ml,
    ):
        if args.calibrate:
            print(calibrate(backend, ml, args.calibrate))
            return
        connected = False
        last_problem = None
        next_check = 0
        while True:
            if not connected and time.monotonic() >= next_check:
                problem = connection_problem(backend, ml)
                if problem is None:
                    connected = True
                    last_problem = None
                    logger.info("Connected to ML")
                elif problem != last_problem:
                    logger.warning("%s. Retrying the connection check.", problem)
                    last_problem = problem
                next_check = time.monotonic() + 5
            try:
                if process_next(backend, ml, path, version, threshold):
                    continue
            except httpx.HTTPError as exc:
                if args.once or isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in (429, 500, 502, 503, 504):
                    raise
                connected = False
                logger.warning("Retrying in 5 seconds after %s", type(exc).__name__)
            if args.once:
                return
            time.sleep(5)


if __name__ == "__main__":
    main()
