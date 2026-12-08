"""insights-api: the orchestrator. It drives the two online processes step by step over REST and keeps
the building session. Background detection reaches it as events, which it only reacts to.
"""
import json
import os
import threading
from contextlib import asynccontextmanager

from fastapi import Query

from poc.shared.bus import BUS_URL, connect, consume
from poc.shared.common import ApiError, create_app, log, meta
from poc.shared.discovery import call
from poc.shared.events import Envelope
from poc.shared.schemas import ErrorBody, Insights, Job, LayoutRequest, Solar

state = connect(os.getenv("STATE_URL", "redis://redis:6379/2"))     # building sessions: owned by insights-api
SESSION_TTL_S = int(os.getenv("SESSION_TTL_S", "900"))
ERRORS = {code: {"model": ErrorBody} for code in (404, 503)}


def load(building_id: str) -> dict | None:
    raw = state.get(f"ins:session:{building_id}")
    return json.loads(raw) if raw else None


def save(session: dict) -> dict:
    state.set(f"ins:session:{session['buildingId']}", json.dumps(session), ex=SESSION_TTL_S)
    return {**session, "meta": meta()}


def evaluate(session: dict, panel_id: str, known_yield: float | None = None) -> dict:
    request = {"roof": session["roof"], "panelId": panel_id, "lat": session["lat"], "lon": session["lon"],
               "specificYieldKwhPerKw": known_yield}
    return Solar(**call("solar-service", "POST", "/solar/evaluate", json=request)).model_dump()


def on_event(event: Envelope) -> None:
    """Choreography: react to the outcome of a detection job; nobody calls insights-api for this."""
    p = event.payload
    session = load(p["building_id"])
    if not session or session["existingPv"].get("jobId") != p["job_id"]:
        return                                                   # the session expired or waits for another job
    if session["existingPv"]["status"] != "pending":
        return                                                   # repeated delivery
    pv = {"status": "unchecked", "jobId": p["job_id"]}
    if event.type == "pv.detect.completed":
        n = p["modules_count"]
        pv = {"status": "detected" if n else "none", "jobId": p["job_id"], "modulesCount": n}
        if n:
            request = {"roof": session["roof"], "modules": {"count": n, "areaM2": p["modules_area_m2"]}}
            session["roof"] = call("roof-service", "POST", "/roofs/obstacles", json=request)["roof"]
    save({**session, "existingPv": pv, "revision": session["revision"] + 1})
    log("session updated", buildingId=p["building_id"], existingPv=pv["status"])


@asynccontextmanager
async def lifespan(_):
    stop = threading.Event()
    listen = (connect(BUS_URL), "insights-api", ["pv.detect.completed", "pv.detect.failed"], on_event, stop)
    threading.Thread(target=consume, args=listen, daemon=True).start()
    yield
    stop.set()


app = create_app("insights-api", "Orchestrates the roof and solar services; keeps building sessions.", lifespan=lifespan)


@app.get("/v1/insights", response_model=Insights, responses=ERRORS)
def insights(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), panelId: str = "mock-400"):
    roof = call("roof-service", "POST", "/roofs/analyse", json={"lat": lat, "lon": lon})
    session = {"buildingId": roof["buildingId"], "lat": lat, "lon": lon, "revision": 1, "roof": roof["roof"],
               "existingPv": roof["existingPv"]}
    session["solar"] = evaluate(session, panelId)
    return save(session)


@app.post("/v1/layout", response_model=Insights, responses=ERRORS)
def layout(request: LayoutRequest):
    session = load(request.buildingId)
    if not session:
        raise ApiError(404, "session_not_found", "call GET /v1/insights for this building first")
    if request.addObstacles:
        edit = {"roof": session["roof"], "addObstacles": [o.model_dump() for o in request.addObstacles]}
        session["roof"] = call("roof-service", "POST", "/roofs/obstacles", json=edit)["roof"]
    solar = session["solar"]                                     # the climate is known: geodata is not called again
    session["solar"] = evaluate(session, request.panelId or solar["panelId"], solar["specificYieldKwhPerKw"])
    return save({**session, "revision": session["revision"] + 1})


@app.get("/v1/jobs/{jobId}", response_model=Job, responses=ERRORS)
def job(jobId: str):
    found = call("pv-detect-api", "GET", f"/jobs/{jobId}")
    session = load(found["buildingId"])
    applied = bool(session) and session["existingPv"]["status"] != "pending"
    return {**found, "applied": applied, "meta": meta()}
