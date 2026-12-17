"""Contracts of the REST interfaces. Field names are camelCase because they are the JSON names."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

JobStatus = Literal["requested", "running", "completed", "failed"]
JOB_TRANSITIONS: dict[str, set[str]] = {
    "requested": {"running"},
    "running": {"completed", "failed"},
    "completed": set(),
    "failed": set(),
}


class Call(BaseModel):
    """One service call made while answering, with the calls it caused in turn."""
    service: str
    instance: str = Field(description="the instance that answered; empty if none was reached")
    method: str
    path: str
    status: int
    ms: float
    calls: list["Call"] = []


class Meta(BaseModel):
    requestId: str
    servedBy: dict[str, str] = Field(description="service -> instance that answered, along the call chain")
    elapsedMs: float
    calls: list[Call] = Field(default=[], description="the service calls of this request as a tree")


class Reply(BaseModel):
    mock: bool = True
    meta: Meta


class Error(BaseModel):
    code: str
    message: str
    service: str
    requestId: str


class ErrorBody(BaseModel):
    error: Error


# ---------------------------------------------------------------- geodata-service
class Building(Reply):
    buildingId: str
    lat: float
    lon: float
    footprintAreaM2: float
    bbox: list[float] = Field(description="minLon, minLat, maxLon, maxLat")
    imageRef: str = Field(description="reference to the image; the raster itself is never sent in JSON")


class Climate(Reply):
    specificYieldKwhPerKw: float


# ---------------------------------------------------------------- roof-service
class Face(BaseModel):
    index: int
    areaM2: float
    usableAreaM2: float
    pitchDeg: float
    azimuthDeg: float


class Obstacle(BaseModel):
    faceIndex: int
    kind: Literal["existing_pv", "user"]
    areaM2: float


class Roof(BaseModel):
    faces: list[Face]
    obstacles: list[Obstacle] = []


class ExistingPv(BaseModel):
    status: Literal["pending", "detected", "none", "unchecked"]
    jobId: str | None = None
    modulesCount: int | None = None


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class ObstacleEdit(BaseModel):
    faceIndex: int = Field(ge=0)
    areaM2: float = Field(gt=0)


class Modules(BaseModel):
    count: int
    areaM2: float


class ObstaclesRequest(BaseModel):
    roof: Roof
    modules: Modules | None = None
    addObstacles: list[ObstacleEdit] = []


class RoofResult(Reply):
    roof: Roof


class RoofAnalysis(RoofResult):
    buildingId: str
    existingPv: ExistingPv


# ---------------------------------------------------------------- solar-service
class EvaluateRequest(Location):
    roof: Roof
    panelId: str = "mock-400"
    specificYieldKwhPerKw: float | None = Field(None, description="if given, the climate is not requested again")


class Solar(BaseModel):
    panelId: str
    panelsCount: int
    capacityKw: float
    yearlyEnergyKwh: float
    energyRangeKwh: list[float]
    specificYieldKwhPerKw: float


class SolarResult(Reply, Solar):
    pass


# ---------------------------------------------------------------- pv-detect
class DetectionRequest(BaseModel):
    buildingId: str
    bbox: list[float]
    imageRef: str


class Detection(Reply):
    buildingId: str
    modulesCount: int
    modulesAreaM2: float


class Job(Reply):
    jobId: str
    buildingId: str
    status: JobStatus
    worker: str | None = None
    error: str | None = None
    createdAt: str
    updatedAt: str
    applied: bool | None = Field(None, description="the result is already in the building session (insights-api only)")


# ---------------------------------------------------------------- insights-api and the gateway
class Insights(Reply):
    buildingId: str
    revision: int
    roof: Roof
    solar: Solar
    existingPv: ExistingPv


class LayoutRequest(BaseModel):
    buildingId: str
    panelId: str | None = None
    addObstacles: list[ObstacleEdit] = []
