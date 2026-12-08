"""Set up and run the backend on Windows or Linux."""
import argparse
import os
from pathlib import Path
import secrets
import shlex
import socket
import subprocess
import sys
import venv
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
PORT = 8000


def local_url():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            # UDP connect finds the local interface without sending a packet.
            probe.connect(("192.0.2.1", 80))
            address = probe.getsockname()[0]
        except OSError as exc:
            raise ValueError("No LAN address detected. Supply --url with your backend URL.") from exc
    return f"http://{address}:{PORT}"


def initialize_settings(url):
    advertised_url = url or local_url()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(ENV_FILE, flags, 0o600), "w", encoding="utf-8") as settings:
        values = {
            "BACKEND_DEVICE_ID": str(uuid4()),
            "BACKEND_USER_ID": str(uuid4()),
            "BACKEND_DEVICE_TOKEN": secrets.token_urlsafe(32),
            "BACKEND_ML_TOKEN": secrets.token_urlsafe(32),
            "BACKEND_USER_TOKEN": secrets.token_urlsafe(32),
            "BACKEND_DB": "backend/backend.sqlite3",
            "BACKEND_WORKER_STATE": "backend/backend-worker.json",
            "BACKEND_SOURCE": "wearable",
            "BACKEND_URL": advertised_url,
        }
        for key, value in values.items():
            settings.write(f"export {key}={shlex.quote(value)}\n")


def read_settings():
    settings = {}
    for number, line in enumerate(ENV_FILE.read_text(encoding="utf-8-sig").splitlines(), 1):
        parts = shlex.split(line, comments=True)
        if not parts:
            continue
        if parts[0] == "export":
            parts = parts[1:]
        if len(parts) != 1 or "=" not in parts[0]:
            raise ValueError(f"Use KEY=value or export KEY=value in .env (line {number}).")
        key, value = parts[0].split("=", 1)
        settings[key] = value
    return settings


def load_settings(url):
    if not ENV_FILE.exists():
        initialize_settings(url)
    settings = read_settings()

    required = (
        "BACKEND_DEVICE_ID", "BACKEND_USER_ID", "BACKEND_DEVICE_TOKEN",
        "BACKEND_ML_TOKEN", "BACKEND_USER_TOKEN",
    )
    missing = [key for key in required if not settings.get(key)]
    if missing:
        raise ValueError(f"Add the existing credentials to .env: {', '.join(missing)}")
    if not settings.get("BACKEND_URL"):
        default_url = url or local_url()
        with ENV_FILE.open("a", encoding="utf-8") as handle:
            handle.write(f"\nexport BACKEND_URL={shlex.quote(default_url)}\n")
        settings["BACKEND_URL"] = default_url
    elif url and url != settings["BACKEND_URL"]:
        raise ValueError("Edit BACKEND_URL in .env to change the saved URL.")
    return settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Backend URL to save on first setup (for example http://192.168.1.50:8000)")
    parser.add_argument("--debug", action="store_true", help="Show detailed backend logs")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="Run the software-only demo")
    mode.add_argument("--worker", action="store_true", help="Run the ML worker with the saved backend settings")
    parser.add_argument("--ml-url", help="ML service URL for the demo or worker")
    args = parser.parse_args()
    if args.ml_url and not (args.demo or args.worker):
        parser.error("--ml-url requires --demo or --worker")
    os.chdir(ROOT)

    try:
        settings = {} if args.demo else load_settings(args.url)
        env_dir = ROOT / ".venv"
        python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not python.is_file():
            venv.EnvBuilder(with_pip=True).create(env_dir)
        subprocess.run(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check",
             "--quiet", "-r", "backend/requirements.txt"],
            check=True,
        )
        if args.demo:
            command = [str(python), "-m", "backend.demo"]
            if args.ml_url:
                command.extend(["--ml-url", args.ml_url])
            return subprocess.call(command)
        if args.worker:
            command = [str(python), "-m", "backend.worker"]
            if args.debug:
                command.append("--debug")
            worker_env = {**os.environ, **settings}
            if args.ml_url:
                worker_env["STRESS_ML_URL"] = args.ml_url
            return subprocess.call(command, env=worker_env)
        print(f"Backend URL: {settings['BACKEND_URL']}")
        print(f"Device ID: {settings['BACKEND_DEVICE_ID']}")
        print(f"Device token: {settings['BACKEND_DEVICE_TOKEN']}", flush=True)
        return subprocess.call(
            [str(python), "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0",
             "--port", str(PORT), "--log-level", "debug" if args.debug else "info"],
            env={**os.environ, **settings},
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Backend startup failed: {exc}\n")
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
