"""Local dashboard accounts, observed readings, and feedback."""
from contextlib import contextmanager, closing
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3

DATABASE = Path(os.environ.get(
    "PHYSIOSENSE_DB", str(Path(__file__).with_name("physiosense.sqlite3"))
))

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    email TEXT PRIMARY KEY, name TEXT NOT NULL, salt TEXT NOT NULL,
    password TEXT NOT NULL, recovery TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS readings (
    owner TEXT NOT NULL, feed TEXT NOT NULL, captured TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (owner, feed, captured)
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, payload TEXT NOT NULL
);
"""


@contextmanager
def database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(DATABASE, os.O_CREAT | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        yield db


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def recovery_hash(code):
    return hashlib.sha256(code.strip().encode()).hexdigest()


def signup(email, name, password):
    salt, recovery = secrets.token_hex(16), secrets.token_urlsafe(24)
    with database() as db:
        db.execute("INSERT INTO accounts VALUES (?, ?, ?, ?, ?)",
                   (email, name, salt, password_hash(password, salt), recovery_hash(recovery)))
    return recovery


def login(email, password):
    with database() as db:
        account = db.execute("SELECT * FROM accounts WHERE email = ?", (email,)).fetchone()
    if account and hmac.compare_digest(account["password"], password_hash(password, account["salt"])):
        return account["name"]
    return None


def reset_password(email, recovery, password):
    salt, new_code = secrets.token_hex(16), secrets.token_urlsafe(24)
    with database() as db:
        row = db.execute("SELECT recovery FROM accounts WHERE email = ?", (email,)).fetchone()
        if not row or not hmac.compare_digest(row["recovery"], recovery_hash(recovery)):
            return None
        updated = db.execute(
            "UPDATE accounts SET salt = ?, password = ?, recovery = ? WHERE email = ? AND recovery = ?",
            (salt, password_hash(password, salt), recovery_hash(new_code), email, row["recovery"]),
        )
        return new_code if updated.rowcount else None


def record(owner, feed, measurement):
    with database() as db:
        db.execute("INSERT OR REPLACE INTO readings VALUES (?, ?, ?, ?)",
                   (owner, feed, measurement["time"], json.dumps(measurement)))


def history(owner, feed, earliest):
    with database() as db:
        rows = db.execute(
            "SELECT payload FROM readings WHERE owner = ? AND feed = ? AND captured >= ? "
            "ORDER BY captured DESC LIMIT 10000", (owner, feed, earliest),
        ).fetchall()
    return [json.loads(row["payload"]) for row in reversed(rows)]


def save_feedback(owner, entry):
    with database() as db:
        db.execute("INSERT INTO feedback(owner, payload) VALUES (?, ?)", (owner, json.dumps(entry)))


def feedback_log(owner):
    with database() as db:
        rows = db.execute("SELECT id, payload FROM feedback WHERE owner = ? ORDER BY id DESC LIMIT 100",
                          (owner,)).fetchall()
    return [dict(json.loads(row["payload"]), id=row["id"]) for row in rows]


def mark_synced(owner, entry):
    with database() as db:
        db.execute("UPDATE feedback SET payload = ? WHERE owner = ? AND id = ?",
                   (json.dumps(dict(entry, syncedToApi=True)), owner, entry["id"]))


def clear_feedback(owner):
    with database() as db:
        db.execute("DELETE FROM feedback WHERE owner = ?", (owner,))
