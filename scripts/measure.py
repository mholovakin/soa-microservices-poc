"""Measure the running stack through the gateway (client-side times).

    python scripts/measure.py          # N=50 requests per process by default

The mock computations take no time, so the numbers show the cost of the hops between services.
"""
import os
import random
import statistics
import time

import httpx

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8080")
N = int(os.getenv("N", "50"))


def timed(send) -> tuple[float, dict]:
    start = time.perf_counter()
    reply = send()
    reply.raise_for_status()
    return (time.perf_counter() - start) * 1000, reply.json()


def show(name: str, values: list[float], unit: str = "ms") -> None:
    p95 = statistics.quantiles(values, n=20)[18] if len(values) >= 20 else max(values)
    print(f"{name:44s} n={len(values):<3d} median {statistics.median(values):8.1f} {unit}   p95 {p95:8.1f} {unit}")


def main() -> None:
    with httpx.Client(base_url=BASE_URL, headers={"X-API-Key": os.getenv("API_KEY", "demo-key")}, timeout=10) as api:
        def click(lon: float = 21.5):
            return api.get("/v1/insights", params={"lat": round(random.uniform(10, 40), 5), "lon": lon})

        warm_up = click().json()["existingPv"]["jobId"]
        while not api.get(f"/v1/jobs/{warm_up}").json()["applied"]:
            time.sleep(0.1)

        completed, applied = [], []                                   # process 3, one job at a time
        for _ in range(5):
            start = time.perf_counter()
            job_id = click(20.5).json()["existingPv"]["jobId"]
            done = None
            while True:
                state = api.get(f"/v1/jobs/{job_id}").json()
                if state["status"] == "completed" and done is None:
                    done = time.perf_counter() - start
                if state["applied"]:
                    break
                time.sleep(0.01)
            completed.append(done * 1000)
            applied.append((time.perf_counter() - start) * 1000)
        show("click -> job completed (1 s of mock work)", completed)
        show("click -> result in the session", applied)

        first = [timed(click) for _ in range(N)]                      # process 1; starts N background jobs
        show("process 1  GET /v1/insights (6 services)", [ms for ms, _ in first])
        building = first[0][1]["buildingId"]
        edit = [timed(lambda: api.post("/v1/layout", json={"buildingId": building, "panelId": random.choice(
            ["mock-400", "mock-450"])})) for _ in range(N)]
        show("process 2  POST /v1/layout (3 services)", [ms for ms, _ in edit])

        start, last = time.perf_counter(), first[-1][1]["existingPv"]["jobId"]
        while not api.get(f"/v1/jobs/{last}").json()["applied"]:
            time.sleep(0.2)
        print(f"backlog of {N} jobs left after process 1: drained in {time.perf_counter() - start:.1f} s more")


if __name__ == "__main__":
    main()
