"""Shared helpers. The e2e and resilience tests talk to the running stack through the gateway only."""
import os
import random
import subprocess
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8080")
API_KEY = os.getenv("API_KEY", "demo-key")
WEB_URL = os.getenv("WEB_URL", "http://127.0.0.1:8081")


@pytest.fixture(scope="session")
def api():
    """HTTP client of the gateway with the demo key; skips the test if the stack is not running."""
    with httpx.Client(base_url=BASE_URL, headers={"X-API-Key": API_KEY}, timeout=10) as client:
        try:
            client.get("/health").raise_for_status()
        except httpx.HTTPError:
            pytest.skip("the stack is not running: docker compose up -d --build --wait")
        yield client


def point(modules: int = 2, lat: float | None = None) -> dict:
    """A fresh random location, so tests never share a building. The mock finds lon % 3 modules."""
    lon = {0: 21.5, 1: 22.5, 2: 20.5}[modules]
    return {"lat": lat if lat is not None else round(random.uniform(10, 40), 5), "lon": lon}


def wait_for(probe, timeout: float = 15, step: float = 0.1):
    """Call probe() until it returns something truthy; fail after the deadline."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := probe():
            return value
        time.sleep(step)
    raise AssertionError(f"condition not met in {timeout} s")


def compose(*args: str) -> str:
    done = subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout


def restore() -> None:
    """Bring every service back to one healthy instance."""
    compose("up", "-d", "--wait", "--no-recreate", "--scale", "solar-service=1", "--scale", "pv-detect-worker=1")
