"""Demo readings and adapters for MDP and the original PhysioSense endpoint."""
from datetime import datetime, timedelta, timezone
import math
from urllib.parse import quote, urlsplit

import httpx

METRICS = {
    "heart_rate": ("Heart rate", "bpm", 0),
    "temperature": ("Skin temperature", "°C", 1),
    "motion": ("Movement", "g", 2),
    "eda": ("Skin conductance", "µS", 2),
}
REFERENCE = {"heart_rate": 71, "temperature": 33.2, "motion": 0.05, "eda": 2.2}
SCENARIOS = ("Resting", "Active", "Elevated stress")
SKIP_REASONS = {
    "missing_signal": "A required sensor signal was missing.",
    "low_signal_quality": "A sensor signal did not meet the quality checks.",
    "high_motion": "Movement was too high for a reliable score.",
    "calibration_required": "The ML service needs a resting baseline.",
    "model_unavailable": "The current model needs all four sensor signals.",
}


def now():
    return datetime.now(timezone.utc)


def iso(value):
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def demo_reading(when, tick, scenario="Resting", eda=True):
    phase = tick / 5
    heart, temp, motion, conductance = {
        "Resting": (71, 33.2, 0.045, 2.2),
        "Active": (112, 33.8, 0.68, 3.5),
        "Elevated stress": (97, 33.0, 0.065, 4.7),
    }[scenario]
    return {
        "time": iso(when),
        "heart_rate": round(heart + 2.8 * math.sin(phase) + 1.2 * math.sin(tick * 1.1)),
        "temperature": round(temp + 0.14 * math.sin(phase / 2), 2),
        "motion": round(motion + 0.025 * abs(math.sin(tick)), 3),
        "eda": round(conductance + 0.18 * math.sin(phase), 2) if eda else None,
        "state": scenario,
        "reason": {
            "Resting": "Heart rate is close to the resting reference, with little movement.",
            "Active": "Heart rate is elevated alongside sustained movement.",
            "Elevated stress": "Heart rate is elevated while movement remains low.",
        }[scenario],
        "score": None,
        "prediction_time": iso(when),
        "quality": {},
    }


def demo_history(days, eda):
    count = {1: 36, 7: 28, 30: 30}[days]
    end = now()
    start = end.replace(hour=0, minute=0, second=0, microsecond=0) if days == 1 else end - timedelta(days=days)
    step = (end - start) / (count - 1)
    return [demo_reading(start + step * i, i * 3, SCENARIOS[(i // 6) % 3], eda) for i in range(count)]


def validate_url(base):
    parsed = urlsplit(base.strip())
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.query or parsed.fragment):
        raise ValueError("Enter a valid HTTP or HTTPS backend URL.")
    parsed.port
    return base.strip().rstrip("/")


def latest(settings):
    headers = {"Authorization": f"Bearer {settings['token']}"} if settings["token"] else {}
    with httpx.Client(base_url=settings["url"], timeout=4, headers=headers) as client:
        if settings["protocol"] == "Legacy":
            response = client.get("/api/latest")
            response.raise_for_status()
            packet = response.json()
            when = parse_time(packet.get("timestamp")) or now()
            values = {"heart_rate": "heartRate", "temperature": "skinTemp", "motion": "movement", "eda": "gsr"}
            if not any(number(packet.get(key)) is not None for key in values.values()):
                raise ValueError("The legacy endpoint returned no readable sensor fields.")
            estimated = packet.get("estimatedState")
            if not isinstance(estimated, str):
                heart_rate, movement = number(packet.get("heartRate")), number(packet.get("movement"))
                if heart_rate is not None and movement is not None:
                    estimated = ("Active" if movement >= .18 else "Elevated stress") if heart_rate > 80.5 else "Resting"
                else:
                    estimated = "Awaiting prediction"
            return {
                "device": "Legacy device", "device_id": "legacy", "source": "legacy", "status": "fresh",
                "reading": dict(
                    {metric: number(packet.get(key)) for metric, key in values.items()},
                    time=iso(when), state=estimated,
                    reason="State estimate from the legacy feed.", score=None,
                    prediction_time=iso(when), quality={},
                ),
            }

        device_id = settings["device_id"]
        if not device_id:
            response = client.get("/api/v1/devices")
            response.raise_for_status()
            devices = response.json().get("items") or []
            if not devices:
                return {"device": "No device", "device_id": "", "source": "", "status": "never_seen", "reading": None}
            device_id = devices[0]["device_id"]
        response = client.get(f"/api/v1/devices/{quote(device_id, safe='')}/latest")
        response.raise_for_status()
        snapshot = response.json()

    device = snapshot.get("device") or {}
    result = {"device": device.get("name", "ESP32"), "device_id": device_id,
              "source": device.get("source", ""), "status": snapshot.get("data_status", "never_seen"),
              "reading": None}
    measurement = snapshot.get("latest_reading")
    if not measurement:
        return result
    prediction = snapshot.get("latest_prediction") or {}
    score = None
    if prediction.get("status") == "scored":
        state = {"non_stress": "No stress detected", "stress": "Elevated stress"}.get(
            prediction.get("label"), "Prediction available"
        )
        reason = "From the most recent 60-second scoring window."
        score = number(prediction.get("stress_probability"))
    elif prediction.get("status") == "skipped":
        state, reason = "Scoring skipped", SKIP_REASONS.get(prediction.get("reason"), "No score for this window.")
    else:
        state, reason = "Awaiting prediction", "The model has not returned a result yet."
    when = parse_time(measurement.get("end_at")) or parse_time(measurement.get("received_at"))
    if not when:
        raise ValueError("The backend returned a reading without a capture time.")
    result["reading"] = {
        "time": iso(when),
        "heart_rate": number(measurement.get("heart_rate_bpm")),
        "temperature": number(measurement.get("skin_temp_c_mean")),
        "motion": number(measurement.get("acc_magnitude_g_std")),
        "eda": number(measurement.get("eda_us_mean")),
        "state": state, "reason": reason, "score": score,
        "prediction_time": prediction.get("end_at"),
        "quality": measurement.get("quality") or {},
    }
    return result


def post_legacy_feedback(settings, entry):
    headers = {"Authorization": f"Bearer {settings['token']}"} if settings["token"] else {}
    try:
        response = httpx.post(settings["url"] + "/api/feedback", headers=headers, json=entry, timeout=4)
        return response.is_success
    except httpx.HTTPError:
        return False
