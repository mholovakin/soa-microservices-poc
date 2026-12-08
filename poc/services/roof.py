"""roof-service: roof faces and obstacles of a building. Stateless: the caller keeps the roof."""
import os

from poc.shared import mocks
from poc.shared.common import ApiError, create_app, log, meta
from poc.shared.discovery import call
from poc.shared.schemas import ErrorBody, Location, ObstaclesRequest, RoofAnalysis, RoofResult

app = create_app("roof-service", "Roof faces and obstacles of a building.")
PV_TIMEOUT_S = float(os.getenv("PV_TIMEOUT_S", "1.0"))


def existing_pv(building: dict, roof: dict) -> tuple[dict, dict]:
    """Ask pv-detect about installed modules. The answer of the click never waits for the detection."""
    try:
        found = call("pv-detect-api", "GET", f"/detections/{building['buildingId']}", timeout=PV_TIMEOUT_S)
    except ApiError as e:
        if e.status != 404:                                  # pv-detect is optional: answer without it
            log("pv-detect unavailable, existing PV is not checked", code=e.code)
            return roof, {"status": "unchecked"}
    else:
        n = found["modulesCount"]
        if n:
            roof = mocks.add_obstacles(roof, [{"faceIndex": 0, "kind": "existing_pv", "areaM2": found["modulesAreaM2"]}])
        return roof, {"status": "detected" if n else "none", "modulesCount": n}
    try:                                                     # not checked yet: start a background job
        request = {k: building[k] for k in ("buildingId", "bbox", "imageRef")}
        job = call("pv-detect-api", "POST", "/detections", json=request, timeout=PV_TIMEOUT_S)
    except ApiError:
        return roof, {"status": "unchecked"}
    return roof, {"status": "pending", "jobId": job["jobId"]}


@app.post("/roofs/analyse", response_model=RoofAnalysis, responses={404: {"model": ErrorBody}, 503: {"model": ErrorBody}})
def analyse(location: Location):
    building = call("geodata-service", "GET", "/buildings/closest", params=location.model_dump())
    roof, pv = existing_pv(building, mocks.roof(building))
    return {"buildingId": building["buildingId"], "roof": roof, "existingPv": pv, "meta": meta()}


@app.post("/roofs/obstacles", response_model=RoofResult, responses={422: {"model": ErrorBody}})
def obstacles(request: ObstaclesRequest):
    new = [{"faceIndex": o.faceIndex, "kind": "user", "areaM2": o.areaM2} for o in request.addObstacles]
    if request.modules and request.modules.count:
        new.append({"faceIndex": 0, "kind": "existing_pv", "areaM2": request.modules.areaM2})
    if any(o["faceIndex"] >= len(request.roof.faces) for o in new):
        raise ApiError(422, "unknown_face", "faceIndex is outside the roof")
    return {"roof": mocks.add_obstacles(request.roof.model_dump(), new), "meta": meta()}
