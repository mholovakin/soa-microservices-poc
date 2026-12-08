"""api-gateway: the only public entry point. Checks the API key and the quota, then routes to insights-api."""
import os

from fastapi import APIRouter, Depends, Query, Request, Security
from fastapi.security import APIKeyHeader

from poc.shared.bus import connect
from poc.shared.common import ApiError, create_app, log, meta
from poc.shared.discovery import SERVICES, call, resolve
from poc.shared.schemas import ErrorBody, Insights, Job, LayoutRequest

app = create_app("api-gateway", "Public API: keys, quotas and routing.")
state = connect(os.getenv("STATE_URL", "redis://redis:6379/1"))     # quota counters: owned by the gateway
KEYS = {key: int(limit) for key, limit in (item.split(":") for item in
                                           os.getenv("API_KEYS", "demo-key:5000,limited-key:3").split(","))}
QUOTA_WINDOW_S = int(os.getenv("QUOTA_WINDOW_S", "60"))
api_key = APIKeyHeader(name="X-API-Key", auto_error=False, description="demo-key")


def client(request: Request, key: str | None = Security(api_key)) -> str:
    """Authenticate the caller and count the request against the quota of the key."""
    if key not in KEYS:
        raise ApiError(401, "unauthorized", "missing or unknown X-API-Key")
    counter = f"gw:quota:{key}"
    used = state.incr(counter)
    if used == 1:
        state.expire(counter, QUOTA_WINDOW_S)                    # the window starts with the first request
    if used > KEYS[key]:
        wait = str(max(state.ttl(counter), 1))
        raise ApiError(429, "quota_exceeded", f"{KEYS[key]} requests per {QUOTA_WINDOW_S} s", headers={"Retry-After": wait})
    log("usage", apiKey=key, path=request.url.path, used=used)   # the usage record of the request
    return key


ERRORS = {code: {"model": ErrorBody} for code in (401, 404, 429, 503)}
v1 = APIRouter(prefix="/v1", dependencies=[Depends(client)], responses=ERRORS)


def forward(method: str, path: str, **kwargs) -> dict:
    return {**call("insights-api", method, path, **kwargs), "meta": meta()}


@v1.get("/insights", response_model=Insights, summary="Roof, panel layout and yearly energy for a point")
def insights(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), panelId: str = "mock-400"):
    return forward("GET", "/v1/insights", params={"lat": lat, "lon": lon, "panelId": panelId})


@v1.post("/layout", response_model=Insights, summary="Recalculate after edits: another panel, more obstacles")
def layout(request: LayoutRequest):
    return forward("POST", "/v1/layout", json=request.model_dump())


@v1.get("/jobs/{jobId}", response_model=Job, summary="Status of a background detection job")
def job(jobId: str):
    return forward("GET", f"/v1/jobs/{jobId}")


@v1.get("/system/discovery", summary="Instances of every service as DNS sees them now")
def discovery() -> dict[str, list[str]]:
    return {service: resolve(service) for service in SERVICES}


app.include_router(v1)
