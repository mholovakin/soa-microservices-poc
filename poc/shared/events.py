"""Contracts of the events: the envelope, the payloads and who publishes and who listens.

Events use snake_case, REST bodies use camelCase.
"""
from __future__ import annotations

from pydantic import BaseModel


class Envelope(BaseModel):
    event_id: str
    type: str
    schema_version: int = 1
    created_at: str
    request_id: str          # the HTTP request that started the process
    payload: dict


class PvDetectRequested(BaseModel):
    job_id: str
    building_id: str
    bbox: list[float]
    image_ref: str


class PvDetectCompleted(BaseModel):
    job_id: str
    building_id: str
    modules_count: int
    modules_area_m2: float
    worker: str


class PvDetectFailed(BaseModel):
    job_id: str
    building_id: str
    reason: str


# type -> (payload model, publisher, consumer groups)
EVENTS: dict[str, tuple[type[BaseModel], str, list[str]]] = {
    "pv.detect.requested": (PvDetectRequested, "pv-detect-api", ["pv-detect-worker"]),
    "pv.detect.completed": (PvDetectCompleted, "pv-detect-worker", ["insights-api"]),
    "pv.detect.failed": (PvDetectFailed, "pv-detect-worker", ["insights-api"]),
}
