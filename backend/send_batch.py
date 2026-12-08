"""Replay an ESP32/gateway batch file using the same HTTP contract as the device."""
import argparse
import os
import random
import time
from pathlib import Path

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("batch", type=Path)
    options = parser.parse_args()
    data = options.batch.read_bytes()
    base = os.environ.get("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
    url = f"{base}/api/v1/devices/{os.environ['BACKEND_DEVICE_ID']}/batches"
    headers = {"Authorization": f"Bearer {os.environ['BACKEND_DEVICE_TOKEN']}",
               "Content-Type": "application/json"}
    with httpx.Client(timeout=15) as client:
        for attempt in range(5):
            delay = min(16, 2 ** attempt) + random.random()
            try:
                result = client.post(url, content=data, headers=headers)
                if result.status_code < 500 and result.status_code != 429:
                    result.raise_for_status()
                    print(result.json())
                    return
                if attempt == 4:
                    result.raise_for_status()
                retry_after = result.headers.get("Retry-After", "")
                if retry_after.isdecimal():
                    delay = max(delay, int(retry_after))
            except httpx.TransportError:
                if attempt == 4:
                    raise
            time.sleep(delay)


if __name__ == "__main__":
    main()
