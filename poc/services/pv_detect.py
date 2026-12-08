"""pv-detect API: accepts detection jobs and serves their results. The work is done by pv_worker."""
import json
import os
import uuid

from fastapi import Response

from poc.shared.bus import BUS_URL, connect, publish
from poc.shared.common import ApiError, create_app, meta, now, request_id
from poc.shared.schemas import JOB_TRANSITIONS, Detection, DetectionRequest, ErrorBody, Job

app = create_app("pv-detect-api", "Detection of installed PV modules as background jobs.")
state = connect(os.getenv("STATE_URL", "redis://redis:6379/3"))     # jobs and results: owned by pv-detect
bus = connect(BUS_URL)
NOT_FOUND = {404: {"model": ErrorBody}}


def load_job(job_id: str) -> dict | None:
    raw = state.get(f"pv:job:{job_id}")
    return json.loads(raw) if raw else None


def save_job(job: dict) -> dict:
    state.set(f"pv:job:{job['jobId']}", json.dumps(job), ex=3600)
    return job


def advance(job: dict, status: str, **changes) -> dict:
    """Move a job to the next status; only the transitions of JOB_TRANSITIONS are allowed."""
    if status not in JOB_TRANSITIONS[job["status"]]:
        raise ValueError(f"job {job['jobId']}: {job['status']} -> {status} is not allowed")
    return {**job, **changes, "status": status, "updatedAt": now()}


@app.get("/detections/{buildingId}", response_model=Detection, responses=NOT_FOUND)
def detection(buildingId: str):
    raw = state.get(f"pv:detection:{buildingId}")
    if not raw:
        raise ApiError(404, "not_detected", "this building has not been checked yet")
    return {**json.loads(raw), "meta": meta()}


@app.post("/detections", status_code=202, response_model=Job)
def create_job(request: DetectionRequest, response: Response):
    job_id = uuid.uuid4().hex[:12]
    if state.set(f"pv:active:{request.buildingId}", job_id, nx=True, ex=300):    # one active job per building
        job = save_job({"jobId": job_id, "buildingId": request.buildingId, "status": "requested",
                        "createdAt": now(), "updatedAt": now()})
        event = {"job_id": job_id, "building_id": request.buildingId, "bbox": request.bbox, "image_ref": request.imageRef}
        publish(bus, "pv.detect.requested", event, request_id.get())
    else:
        job = load_job(state.get(f"pv:active:{request.buildingId}") or "")
        if not job:                                              # it finished between the two reads
            raise ApiError(409, "job_finished", "the job has just finished, ask for the detection")
    response.headers["Location"] = f"/jobs/{job['jobId']}"
    return {**job, "meta": meta()}


@app.get("/jobs/{jobId}", response_model=Job, responses=NOT_FOUND)
def job(jobId: str):
    found = load_job(jobId)
    if not found:
        raise ApiError(404, "job_not_found", "unknown jobId")
    return {**found, "meta": meta()}
