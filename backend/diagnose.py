"""Check backend and ML connectivity from the computer running this command."""
import argparse
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
import socket
from urllib.parse import urlsplit
from uuid import UUID

from .start import ENV_FILE, read_settings

TIMEOUT = 5


def check_http(label, connection, path, token=None, expected=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            print(f"FAIL {label}: HTTP {response.status} {response.reason}")
            return False
        if expected:
            data = json.loads(response.read(8192))
            if not isinstance(data, dict) or data.get("status") != expected:
                print(f"FAIL {label}: unexpected health response")
                return False
        print(f"PASS {label}: HTTP 200")
        return True
    except (OSError, HTTPException, ValueError) as exc:
        print(f"FAIL {label}: {type(exc).__name__} during HTTP request")
        return False
    finally:
        connection.close()


def check_service(label, base, auth=None):
    try:
        url = urlsplit(base)
        if (url.scheme not in ("http", "https") or not url.hostname
                or url.username is not None or url.query or url.fragment):
            raise ValueError
        secure = url.scheme == "https"
        port = url.port or (443 if secure else 80)
    except ValueError:
        print(f"FAIL {label}: use an http:// or https:// base URL without credentials or a query")
        return False

    try:
        with socket.create_connection((url.hostname, port), timeout=TIMEOUT):
            print(f"PASS {label} TCP: {url.hostname} port {port}")
    except socket.gaierror:
        print(f"FAIL {label} DNS: hostname could not be resolved")
        return False
    except OSError as exc:
        print(f"FAIL {label} TCP: {type(exc).__name__} on port {port}")
        return False

    transport = HTTPSConnection if secure else HTTPConnection
    connection = transport(url.hostname, port, timeout=TIMEOUT)
    prefix = url.path.rstrip("/")
    if not check_http(f"{label} health", connection, prefix + "/health", expected="ok"):
        return False
    if auth:
        path, token = auth
        return check_http(f"{label} authenticated check", connection, prefix + path, token)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", nargs="?", const="", metavar="URL", help="Check the backend")
    parser.add_argument("--ml", nargs="?", const="", metavar="URL", help="Check the ML service")
    parser.add_argument("--role", choices=("device", "ml", "user"), help="Also check this backend credential")
    args = parser.parse_args()

    try:
        settings = {**(read_settings() if ENV_FILE.is_file() else {}), **os.environ}
    except (OSError, ValueError) as exc:
        parser.error(f"Could not read .env: {exc}")

    auth = None
    if args.role:
        key = f"BACKEND_{args.role.upper()}_TOKEN"
        token = settings.get(key)
        if not token:
            parser.error(f"Set {key} in the environment or .env")
        path = "/api/v1/devices" if args.role == "user" else "/api/v1/ml/windows?limit=1"
        if args.role == "device":
            try:
                device = UUID(settings.get("BACKEND_DEVICE_ID", ""))
            except ValueError:
                parser.error("Set BACKEND_DEVICE_ID to the provisioned device UUID")
            path = f"/api/v1/devices/{device}/ping"
        auth = path, token

    results = []
    if args.backend is not None or args.ml is None or auth:
        base = args.backend or settings.get("BACKEND_URL") or "http://127.0.0.1:8000"
        results.append(check_service("Backend", base, auth))
    if args.ml is not None:
        base = args.ml or settings.get("STRESS_ML_URL") or "http://127.0.0.1:8001"
        results.append(check_service("ML", base))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
