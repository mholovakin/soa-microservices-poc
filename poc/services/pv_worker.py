"""pv-detect worker: takes `pv.detect.requested` from the bus, "detects", publishes the outcome.

Workers are never called and never looked up: they pull work. Several workers share one consumer group.
"""
import json
import os
import time

from poc.services.pv_detect import advance, bus, load_job, save_job, state
from poc.shared import mocks
from poc.shared.bus import consume, publish
from poc.shared.common import HOST, log
from poc.shared.events import Envelope

WORK_SECONDS = float(os.getenv("PV_WORK_SECONDS", "1.0"))
RESULT_TTL_S = int(os.getenv("PV_RESULT_TTL_S", "60"))      # then the building is checked again


def handle(event: Envelope) -> None:
    p = event.payload
    job = load_job(p["job_id"])
    if not job or job["status"] in ("completed", "failed"):      # repeated delivery: nothing to do
        return
    if job["status"] == "requested":
        job = save_job(advance(job, "running", worker=HOST))
    time.sleep(WORK_SECONDS)                                     # stands for the slow model
    ids = {"job_id": job["jobId"], "building_id": job["buildingId"]}
    try:
        count, area = mocks.detect(p["bbox"])
    except ValueError as e:
        save_job(advance(job, "failed", error=str(e)))
        publish(bus, "pv.detect.failed", {**ids, "reason": str(e)}, event.request_id)
    else:
        result = {"buildingId": job["buildingId"], "modulesCount": count, "modulesAreaM2": area, "mock": True}
        state.set(f"pv:detection:{job['buildingId']}", json.dumps(result), ex=RESULT_TTL_S)
        save_job(advance(job, "completed"))
        outcome = {**ids, "modules_count": count, "modules_area_m2": area, "worker": HOST}
        publish(bus, "pv.detect.completed", outcome, event.request_id)
    state.delete(f"pv:active:{job['buildingId']}")


if __name__ == "__main__":
    log("worker started")
    consume(bus, "pv-detect-worker", ["pv.detect.requested"], handle)
