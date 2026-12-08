import hmac
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import fmean, pstdev
from math import hypot
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import OperationalError

from .contracts import Batch, Prediction
from .store import open_store

logger = logging.getLogger("uvicorn.error")


def timestamp(value=None):
    return (value or datetime.now(timezone.utc)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def create_app(db_path=None, *, settings=None):
    config = os.environ if settings is None else settings
    credentials = HTTPBearer(auto_error=False)

    @asynccontextmanager
    async def lifespan(app):
        app.state.device = str(UUID(config["BACKEND_DEVICE_ID"]))
        app.state.user = str(UUID(config["BACKEND_USER_ID"]))
        if config.get("BACKEND_SOURCE", "wearable") not in ("wearable", "synthetic"):
            raise RuntimeError("BACKEND_SOURCE must be wearable or synthetic")
        tokens = [config["BACKEND_" + role + "_TOKEN"] for role in ("DEVICE", "ML", "USER")]
        if len(set(tokens)) != 3 or any(len(token) < 24 for token in tokens):
            raise RuntimeError("Configure three distinct tokens of at least 24 characters")
        app.state.db = open_store(
            Path(db_path or config.get("BACKEND_DB", "backend.sqlite3")),
            encode([app.state.device, app.state.user, config.get("BACKEND_SOURCE", "wearable")]),
        )
        logger.info("Backend ready device_id=%s source=%s", app.state.device, config.get("BACKEND_SOURCE", "wearable"))
        try:
            yield
        finally:
            app.state.db.dispose()

    app = FastAPI(title="Backend", lifespan=lifespan)

    def require(role):
        def check(auth: HTTPAuthorizationCredentials | None = Depends(credentials)):
            if auth is None:
                raise HTTPException(401, "A bearer token is required", headers={"WWW-Authenticate": "Bearer"})
            # Compare bytes so malformed non-ASCII credentials cannot cause a 500.
            actual = auth.credentials.encode()
            if hmac.compare_digest(actual, config["BACKEND_" + role + "_TOKEN"].encode()):
                return
            if any(hmac.compare_digest(actual, config["BACKEND_" + other + "_TOKEN"].encode())
                   for other in ("DEVICE", "ML", "USER") if other != role):
                raise HTTPException(403, "Token role is not allowed")
            raise HTTPException(401, "Invalid bearer token", headers={"WWW-Authenticate": "Bearer"})
        return Depends(check)

    def error(status, code, message, details=(), headers=None):
        return JSONResponse({"error": {"code": code, "message": message, "details": list(details)}},
                            status_code=status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        items = exc.errors()
        status = 400 if any(item["type"] == "json_invalid" for item in items) else 422
        fields = [".".join(map(str, item["loc"])) if item["type"] != "extra_forbidden"
                  else "<unknown field>" for item in items[:8]]
        logger.warning("Request validation failed method=%s path=%s status=%s fields=%s",
                       request.method, request.scope["route"].path, status, ",".join(fields))
        return error(status, "bad_request" if status == 400 else "validation_error",
                     "Invalid request", ({"field": ".".join(map(str, item["loc"])),
                                          "message": item["msg"]} for item in items))

    @app.exception_handler(HTTPException)
    async def rejected(request, exc):
        codes = {400: "bad_request", 401: "unauthenticated", 403: "forbidden",
                 404: "not_found", 409: "conflict", 413: "body_too_large", 422: "validation_error"}
        logger.warning("Request rejected method=%s path=%s status=%s reason=%s",
                       request.method, request.scope["route"].path, exc.status_code, exc.detail)
        return error(exc.status_code, codes.get(exc.status_code, "request_failed"), exc.detail,
                     headers=exc.headers)

    @app.exception_handler(OperationalError)
    async def db_error(request, exc):
        code = getattr(exc.orig, "sqlite_errorcode", 0)
        logger.error("SQLite operation failed method=%s path=%s sqlite_code=%s",
                     request.method, request.scope["route"].path, code)
        if (code & 255) in (5, 6):
            return error(503, "temporarily_unavailable", "SQLite is busy", headers={"Retry-After": "1"})
        return error(500, "internal_error", "Database operation failed")

    class PayloadLimit:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http" or scope["method"] != "POST":
                await self.app(scope, receive, send)
                return
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > 128 * 1024:
                    logger.warning("Upload rejected status=413 reason=body_too_large")
                    await error(413, "body_too_large", "Maximum request size is 128 KiB")(scope, receive, send)
                    return
                if not message.get("more_body", False):
                    break

            async def replay():
                nonlocal body
                if body is None:
                    return await receive()
                message = {"type": "http.request", "body": bytes(body), "more_body": False}
                body = None
                return message

            await self.app(scope, replay, send)

    app.add_middleware(PayloadLimit)

    def device_record():
        return {"device_id": app.state.device, "name": config.get("BACKEND_DEVICE_NAME", "ESP32"),
                "source": config.get("BACKEND_SOURCE", "wearable")}

    def check_device(device_id):
        if str(device_id) != app.state.device:
            raise HTTPException(404, "Device not found")

    def metadata(body):
        return {key: body[key] for key in ("session_started_at", "purpose", "source", "rates")}

    def get_window(row):
        meta = json.loads(row["metadata"])
        return {"window_id": row["id"], "device_id": app.state.device, "user_id": app.state.user,
                "session_id": row["session"], "purpose": meta["purpose"], "source": meta["source"],
                "start_at": row["start"], "end_at": row["end"],
                "input_status": "complete" if row["complete"] else "incomplete"}

    def result(row, window):
        return dict(json.loads(row["body"]), prediction_id=row["id"],
                    device_id=window["device_id"], session_id=window["session_id"],
                    source=window["source"], start_at=window["start_at"],
                    end_at=window["end_at"], received_at=row["received"])

    window_query = """SELECT w.*,s.metadata FROM windows w JOIN sessions s ON s.id=w.session"""

    @app.get("/health")
    def health():
        with app.state.db.connect() as db:
            db.exec_driver_sql("SELECT id FROM deployment WHERE id=1").scalar_one()
        return {"status": "ok"}

    @app.get("/api/v1/devices/{device_id}/ping", dependencies=[require("DEVICE")])
    def device_ping(device_id: UUID):
        check_device(device_id)
        return {"status": "ok", "device_id": str(device_id)}

    @app.post("/api/v1/devices/{device_id}/batches", status_code=201, dependencies=[require("DEVICE")])
    def ingest(device_id: UUID, batch: Batch, response: Response):
        check_device(device_id)
        if batch.source != device_record()["source"]:
            raise HTTPException(403, "Batch source differs from the device profile")
        if batch.rates.eda_hz is not None and config.get("BACKEND_ENABLE_EDA") != "1":
            raise HTTPException(422, "This device profile does not accept EDA")
        body = batch.wire()
        session = str(batch.session_id)
        try:
            start = batch.session_started_at + timedelta(seconds=batch.sequence * 10)
            end = start + timedelta(seconds=10)
        except OverflowError:
            raise HTTPException(422, "Batch capture time outside supported range") from None
        now = datetime.now(timezone.utc)
        summary = {
            "heart_rate_bpm": batch.heart_rate_bpm if batch.quality.heart_rate == "ok" else None,
            "skin_temp_c_mean": fmean(batch.skin_temp_c) if batch.quality.temp == "ok" else None,
            "acc_magnitude_g_std": pstdev(hypot(*xyz) for xyz in batch.acc_g)
            if batch.quality.acc == "ok" else None,
            "quality": body["quality"],
        }
        with app.state.db.begin() as db:
            db.exec_driver_sql("BEGIN IMMEDIATE")
            existing = db.exec_driver_sql(
                "SELECT * FROM batches WHERE session=? AND seq=?", (session, batch.sequence)
            ).mappings().first()
            if existing:
                if existing["body"] != encode(body):
                    raise HTTPException(409, "Batch sequence already has a different payload")
                logger.debug("Batch replay session_id=%s sequence=%s batch_id=%s", session, batch.sequence, existing["id"])
                response.status_code = 200
                return {"batch_id": existing["id"], "session_id": session, "sequence": batch.sequence,
                        "received_at": existing["received"], "duplicate": True}
            if end > now + timedelta(seconds=30) or end < now - timedelta(days=7):
                raise HTTPException(422, "Batch capture time outside the upload interval")
            meta = encode(metadata(body))
            db.exec_driver_sql("INSERT OR IGNORE INTO sessions VALUES (?,?,?)",
                               (session, str(device_id), meta))
            stored = db.exec_driver_sql("SELECT metadata,device FROM sessions WHERE id=?",
                                        (session,)).one()
            if stored != (meta, str(device_id)):
                raise HTTPException(409, "Session metadata differs from the original batch")
            batch_id, received = str(uuid4()), timestamp(now)
            db.exec_driver_sql("INSERT INTO batches VALUES (?,?,?,?,?,?,?,?)",
                               (batch_id, session, batch.sequence, encode(body), received,
                                timestamp(start), timestamp(end), encode(summary)))
            windows_created = 0
            for first in range(max(0, batch.sequence - 5), batch.sequence + 1):
                rows = db.exec_driver_sql(
                    "SELECT body,start,end FROM batches WHERE session=? AND seq BETWEEN ? AND ? ORDER BY seq",
                    (session, first, first + 5),
                ).mappings().all()
                if len(rows) != 6:
                    continue
                complete = all(json.loads(row["body"])["quality"][channel] == "ok"
                               for row in rows for channel in ("ppg", "acc", "temp"))
                window_id = str(uuid4())
                inserted = db.exec_driver_sql(
                    "INSERT OR IGNORE INTO windows (id,session,first_seq,start,end,complete) VALUES (?,?,?,?,?,?)",
                    (window_id, session, first, rows[0]["start"], rows[-1]["end"], complete),
                )
                windows_created += inserted.rowcount
                if inserted.rowcount:
                    logger.debug("Window created window_id=%s session_id=%s first_sequence=%s complete=%s",
                                 window_id, session, first, complete)
        logger.info("Batch saved session_id=%s sequence=%s batch_id=%s windows_created=%s",
                    session, batch.sequence, batch_id, windows_created)
        return {"batch_id": batch_id, "session_id": session, "sequence": batch.sequence,
                "received_at": received, "duplicate": False}

    @app.get("/api/v1/ml/windows", dependencies=[require("ML")])
    def windows(cursor: str | None = None, limit: int = Query(20, ge=1, le=100),
                device_id: UUID | None = None, session_id: UUID | None = None,
                purpose: str | None = Query(None, pattern="^(monitoring|calibration)$")):
        filters = (str(device_id) if device_id else "", str(session_id) if session_id else "", purpose or "")
        position = 0
        if cursor:
            try:
                raw, signature = cursor.rsplit(".", 1)
                expected = hmac.digest(config["BACKEND_ML_TOKEN"].encode(), raw.encode(), "sha256").hex()
                position, *old_filters = json.loads(bytes.fromhex(raw))
                if tuple(old_filters) != filters or not hmac.compare_digest(expected, signature):
                    raise ValueError
            except (ValueError, TypeError):
                raise HTTPException(400, "Invalid window cursor") from None
        with app.state.db.connect() as db:
            rows = db.exec_driver_sql(
                window_query + """ WHERE w.ordinal>? AND (?='' OR s.device=?)
                    AND (?='' OR w.session=?) AND (?='' OR json_extract(s.metadata,'$.purpose')=?)
                    ORDER BY w.ordinal LIMIT ?""",
                (position, filters[0], filters[0], filters[1], filters[1], filters[2], filters[2], limit),
            ).mappings().all()
        raw = encode([rows[-1]["ordinal"] if rows else position, *filters]).encode().hex()
        signature = hmac.digest(config["BACKEND_ML_TOKEN"].encode(), raw.encode(), "sha256").hex()
        return {"items": [get_window(row) for row in rows], "next_cursor": raw + "." + signature}

    @app.get("/api/v1/ml/windows/{window_id}", dependencies=[require("ML")])
    def window_detail(window_id: UUID):
        with app.state.db.connect() as db:
            window = db.exec_driver_sql(window_query + " WHERE w.id=?", (str(window_id),)).mappings().first()
            if window is None:
                raise HTTPException(404, "Window not found")
            rows = db.exec_driver_sql(
                "SELECT body FROM batches WHERE session=? AND seq BETWEEN ? AND ? ORDER BY seq",
                (window["session"], window["first_seq"], window["first_seq"] + 5),
            )
            return {"window": get_window(window), "batches": [json.loads(row.body) for row in rows]}

    @app.post("/api/v1/ml/predictions", status_code=201, dependencies=[require("ML")])
    def submit(prediction: Prediction, response: Response):
        body = encode(prediction.model_dump(mode="json"))
        key = (str(prediction.window_id), prediction.model_version)
        with app.state.db.begin() as db:
            db.exec_driver_sql("BEGIN IMMEDIATE")
            window = db.exec_driver_sql(window_query + " WHERE w.id=?", (key[0],)).mappings().first()
            if window is None:
                raise HTTPException(404, "Window not found")
            window = get_window(window)
            if window["purpose"] != "monitoring" or (
                window["input_status"] == "incomplete" and prediction.status == "scored"
            ):
                raise HTTPException(422, "This window cannot accept the result")
            if window["source"] == "wearable" and prediction.model_version.startswith("mock"):
                raise HTTPException(403, "Mock results require a synthetic device")
            row = db.exec_driver_sql("SELECT * FROM predictions WHERE window_id=? AND version=?", key).mappings().first()
            if row:
                if row["body"] != body:
                    raise HTTPException(409, "Model version already recorded a different result")
                response.status_code = 200
                return result(row, window)
            row = {"id": str(uuid4()), "received": timestamp(), "body": body}
            db.exec_driver_sql(
                "INSERT INTO predictions (id,window_id,version,body,received) VALUES (?,?,?,?,?)",
                (row["id"], *key, body, row["received"]),
            )
        logger.info("Prediction saved window_id=%s version=%s status=%s reason=%s",
                    key[0], key[1], prediction.status, prediction.reason)
        return result(row, window)

    @app.get("/api/v1/devices", dependencies=[require("USER")])
    def devices():
        return {"items": [device_record()]}

    @app.get("/api/v1/devices/{device_id}/latest", dependencies=[require("USER")])
    def latest(device_id: UUID):
        check_device(device_id)
        with app.state.db.connect() as db:
            # SQLite needs an explicit read transaction to share a snapshot across SELECTs.
            db.exec_driver_sql("BEGIN")
            batch = db.exec_driver_sql("SELECT * FROM batches ORDER BY end DESC,id DESC LIMIT 1").mappings().first()
            received = db.exec_driver_sql("SELECT max(received) FROM batches").scalar()
            row = db.exec_driver_sql("""SELECT p.*,w.session,w.start,w.end
                FROM predictions p JOIN windows w ON w.id=p.window_id
                ORDER BY w.end DESC,p.ordinal DESC LIMIT 1""").mappings().first()
        context = {"device_id": str(device_id), "source": device_record()["source"]}
        reading = None
        if batch:
            reading = dict(json.loads(batch["summary"]), batch_id=batch["id"], session_id=batch["session"],
                           source=context["source"], start_at=batch["start"], end_at=batch["end"],
                           received_at=batch["received"])
        prediction = result(row, dict(context, session_id=row["session"], start_at=row["start"],
                                       end_at=row["end"])) if row else None
        freshness = "never_seen" if not batch else (
            "fresh" if batch["end"] >= timestamp(datetime.now(timezone.utc) - timedelta(seconds=30))
            else "stale")
        return {"device": device_record(), "data_status": freshness, "last_received_at": received,
                "latest_reading": reading, "latest_prediction": prediction}

    return app


app = create_app()
