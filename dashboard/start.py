"""Launch PhysioSense with the local backend's dashboard credentials."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.start import ENV_FILE, read_settings


def main():
    try:
        settings = read_settings() if ENV_FILE.is_file() else {}
    except (OSError, ValueError) as exc:
        print(f"Could not read backend settings: {exc}", file=sys.stderr)
        return 1
    token = os.getenv("PHYSIOSENSE_BACKEND_TOKEN") or settings.get("BACKEND_USER_TOKEN")
    if not token:
        print("Start the backend once to create its .env, then rerun this launcher.", file=sys.stderr)
        return 1
    env = {
        **os.environ,
        "PHYSIOSENSE_BACKEND_URL": os.getenv("PHYSIOSENSE_BACKEND_URL", "http://127.0.0.1:8000"),
        "PHYSIOSENSE_BACKEND_TOKEN": token,
    }
    try:
        return subprocess.call(
            [sys.executable, "-m", "streamlit", "run", "app.py", "--server.address", "127.0.0.1"],
            cwd=ROOT / "dashboard",
            env=env,
        )
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
