import math
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app, timestamp
from backend.worker import calibrate, connection_problem, prediction_for, process_next


@pytest.fixture
def bridge(tmp_path):
    config = {
        "BACKEND_DEVICE_ID": str(uuid4()), "BACKEND_USER_ID": str(uuid4()),
        "BACKEND_SOURCE": "synthetic", "BACKEND_ENABLE_EDA": "1",
        **{f"BACKEND_{role}_TOKEN": secrets.token_urlsafe(32) for role in ("DEVICE", "ML", "USER")},
    }
    with TestClient(create_app(tmp_path / "bridge.sqlite3", settings=config)) as client:
        yield client, config


def headers(config, role):
    return {"Authorization": "Bearer " + config[f"BACKEND_{role}_TOKEN"]}


def capture(client, config, *, count=6, purpose="monitoring", eda=False):
    session = str(uuid4())
    anchor = timestamp(datetime.now(timezone.utc) - timedelta(seconds=count * 10 + 15))
    path = f"/api/v1/devices/{config['BACKEND_DEVICE_ID']}/batches"
    for seq in range(count):
        batch = {
            "session_id": session, "session_started_at": anchor, "purpose": purpose,
            "source": "synthetic", "sequence": seq,
            "rates": {"ppg_hz": 64, "acc_hz": 32, "temp_hz": 4},
            "quality": {"ppg": "ok", "acc": "ok", "temp": "ok", "heart_rate": "ok"},
            "ppg_ir_counts": [round(50000 + 1500 * math.sin(i * math.tau * 1.2 / 64)) for i in range(640)],
            "acc_g": [[0, 0, 1]] * 320, "skin_temp_c": [32.5] * 40, "heart_rate_bpm": 72,
        }
        if eda:
            batch["rates"]["eda_hz"] = 4
            batch["quality"]["eda"] = "ok"
            batch["eda_us"] = [1.0] * 40
        response = client.post(path, json=batch, headers=headers(config, "DEVICE"))
        assert response.status_code == 201, response.text
    replay = client.post(path, json=batch, headers=headers(config, "DEVICE"))
    assert replay.status_code == 200 and replay.json()["duplicate"]
    batch["heart_rate_bpm"] = 73
    assert client.post(path, json=batch, headers=headers(config, "DEVICE")).status_code == 409
    return session


def backend_api(client, config):
    def forward(request):
        url = "/api/v1" + request.url.raw_path.decode()
        response = client.request(request.method, url, content=request.content,
                                  headers={**request.headers, **headers(config, "ML")})
        return httpx.Response(response.status_code, content=response.content)
    return httpx.Client(base_url="http://backend", transport=httpx.MockTransport(forward))


def latest(client, config):
    url = f"/api/v1/devices/{config['BACKEND_DEVICE_ID']}/latest"
    response = client.get(url, headers=headers(config, "USER"))
    assert response.status_code == 200
    return response.json()


def test_three_sensor_batch_is_saved_and_worker_does_not_send_fabricated_eda(bridge, tmp_path):
    client, config = bridge
    capture(client, config)

    def unexpected_request(request):
        pytest.fail(f"Unexpected upstream request: {request.url}")

    path = tmp_path / "state.json"
    with backend_api(client, config) as backend, httpx.Client(
        base_url="http://ml", transport=httpx.MockTransport(unexpected_request)
    ) as ml:
        assert process_next(backend, ml, path, "model-v1", 0.5)
        assert not process_next(backend, ml, path, "model-v1", 0.5)
        with pytest.raises(ValueError, match="changing the threshold"):
            process_next(backend, ml, path, "model-v1", 0.7)
    view = latest(client, config)
    assert view["latest_reading"]["heart_rate_bpm"] == 72
    assert view["latest_prediction"]["status"] == "skipped"
    assert view["latest_prediction"]["reason"] == "model_unavailable"


def test_bridge_scores_with_unmodified_teammate_service(bridge, tmp_path, monkeypatch):
    repository = os.environ.get("STRESS_ML_TEST_REPO")
    if not repository:
        pytest.skip("Set STRESS_ML_TEST_REPO to the teammate's checkout")
    monkeypatch.syspath_prepend(repository)
    monkeypatch.setenv("STRESS_USER_MODELS_DIR", str(tmp_path / "user-models"))
    monkeypatch.setenv("STRESS_GLOBAL_MODEL", str(Path(repository) / "models/global_stress_model.joblib"))
    from src.api import app as ml_app

    client, config = bridge
    session = capture(client, config, count=18, purpose="calibration", eda=True)
    capture(client, config, eda=True)
    with backend_api(client, config) as backend, TestClient(ml_app) as ml:
        monitoring = backend.get("/ml/windows", params={"purpose": "monitoring"}).json()["items"][0]
        detail = backend.get(f"/ml/windows/{monitoring['window_id']}").json()
        assert prediction_for(detail, ml, "model-v1", 0.5)["reason"] == "calibration_required"
        page = backend.get("/ml/windows", params={"session_id": session, "purpose": "calibration"}).json()
        ids = [page["items"][i]["window_id"] for i in (0, 6, 12)]
        assert calibrate(backend, ml, ids)["status"] == "calibrated"
        assert process_next(backend, ml, tmp_path / "state.json", "model-v1", 0.5)
    prediction = latest(client, config)["latest_prediction"]
    assert prediction["status"] == "scored"
    assert prediction["source"] == "synthetic"
    assert 0 <= prediction["stress_probability"] <= 1


def test_wrong_ml_route_surfaces_http_error_without_advancing_checkpoint(bridge, tmp_path):
    client, config = bridge
    capture(client, config, eda=True)
    state = tmp_path / "worker.json"
    with backend_api(client, config) as backend, httpx.Client(
        base_url="http://ml",
        transport=httpx.MockTransport(lambda _request: httpx.Response(404, text="Not found")),
    ) as ml:
        with pytest.raises(httpx.HTTPStatusError) as error:
            process_next(backend, ml, state, "model-v1", 0.5)
    assert error.value.response.status_code == 404
    assert not state.exists()


def test_rejects_oversized_upload_and_wrong_role(bridge):
    client, config = bridge
    url = f"/api/v1/devices/{config['BACKEND_DEVICE_ID']}/batches"
    oversized = client.post(url, content=b"x" * (128 * 1024 + 1), headers=headers(config, "DEVICE"))
    assert oversized.status_code == 413
    wrong_role = client.get("/api/v1/ml/windows", headers=headers(config, "DEVICE"))
    assert wrong_role.status_code == 403


def test_connection_check_requires_backend_access_and_ml_readiness(bridge):
    client, config = bridge
    with (
        backend_api(client, config) as backend,
        httpx.Client(base_url="http://ml", transport=httpx.MockTransport(
            lambda _request: httpx.Response(503)
        )) as unavailable,
        httpx.Client(base_url="http://ml", transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json={"status": "ok"})
        )) as ready,
    ):
        assert connection_problem(backend, unavailable) == "ML connection check returned HTTP 503"
        assert connection_problem(backend, ready) is None
        with httpx.Client(base_url="http://backend/api/v1", transport=httpx.MockTransport(
            lambda _request: httpx.Response(401)
        )) as unauthorized:
            assert connection_problem(unauthorized, ready) == "Backend connection check returned HTTP 401"


def test_calibration_requires_three_distinct_windows():
    window_id = str(uuid4())
    with pytest.raises(ValueError, match="three distinct"):
        calibrate(None, None, [window_id] * 3)


def test_health_and_upload_diagnostics(bridge, caplog):
    client, config = bridge
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    path = f"/api/v1/devices/{config['BACKEND_DEVICE_ID']}/batches"
    response = client.post(path, json={}, headers=headers(config, "DEVICE"))
    assert response.status_code == 422
    assert "Request validation failed" in caplog.text
    assert "body.session_id" in caplog.text
    assert config["BACKEND_DEVICE_TOKEN"] not in caplog.text


def test_device_ping_checks_token_role_and_device_id(bridge):
    client, config = bridge
    device_id = config["BACKEND_DEVICE_ID"]
    path = f"/api/v1/devices/{device_id}/ping"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=headers(config, "USER")).status_code == 403
    assert client.get(f"/api/v1/devices/{uuid4()}/ping", headers=headers(config, "DEVICE")).status_code == 404
    assert client.get(path, headers=headers(config, "DEVICE")).json() == {
        "status": "ok",
        "device_id": device_id,
    }
