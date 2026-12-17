"""End-to-end tests of the three processes through the public API (the stack must be running)."""
import json
import uuid

import httpx
import pytest

from conftest import API_KEY, BASE_URL, WEB_URL, compose, point, wait_for

pytestmark = pytest.mark.e2e
ONLINE = {"api-gateway", "insights-api", "roof-service", "solar-service", "geodata-service", "pv-detect-api"}


def insights(api, where: dict, **kwargs) -> dict:
    reply = api.get("/v1/insights", params=where, **kwargs)
    assert reply.status_code == 200, reply.text
    return reply.json()


def job(api, job_id: str) -> dict:
    return api.get(f"/v1/jobs/{job_id}").json()


def test_health_and_discovery(api):
    assert api.get("/health").json()["service"] == "api-gateway"
    found = api.get("/v1/system/discovery").json()
    assert set(found) == ONLINE - {"api-gateway"}
    assert all(len(addresses) == 1 for addresses in found.values())


def test_web_client(api):
    """The page is served, and its calls reach the gateway through the same origin."""
    assert "<title>" in httpx.get(WEB_URL).text
    assert len(httpx.get(f"{WEB_URL}/scene.json").json()["buildings"]) > 10
    assert httpx.get(f"{WEB_URL}/v1/system/discovery").status_code == 401
    assert httpx.get(f"{WEB_URL}/v1/system/discovery", headers={"X-API-Key": API_KEY}).status_code == 200


def test_auth_required():
    for headers in ({}, {"X-API-Key": "wrong"}):
        reply = httpx.get(f"{BASE_URL}/v1/insights", params=point(), headers=headers)
        assert reply.status_code == 401 and reply.json()["error"]["code"] == "unauthorized"


def test_quota_429():
    """limited-key allows 3 requests per window; the test also passes if the window is already used up."""
    replies = [httpx.get(f"{BASE_URL}/v1/system/discovery", headers={"X-API-Key": "limited-key"}) for _ in range(5)]
    codes = [r.status_code for r in replies]
    assert codes.count(200) <= 3 and codes[-1] == 429 and set(codes) <= {200, 429}
    assert codes == sorted(codes)                                     # every 200 comes before the first 429
    assert int(replies[-1].headers["Retry-After"]) >= 1
    assert replies[-1].json()["error"]["code"] == "quota_exceeded"


def test_insights_happy_path(api):
    """Process 1: one call of the orchestrator goes through all online services."""
    rid = f"test-{uuid.uuid4().hex[:8]}"
    reply = api.get("/v1/insights", params=point(), headers={"X-Request-Id": rid})
    body = reply.json()
    assert reply.status_code == 200 and reply.headers["X-Request-Id"] == rid
    assert body["mock"] is True and body["revision"] == 1 and body["meta"]["requestId"] == rid
    assert len(body["roof"]["faces"]) >= 2 and body["solar"]["panelsCount"] > 0
    low, high = body["solar"]["energyRangeKwh"]
    assert low < body["solar"]["yearlyEnergyKwh"] < high
    assert body["existingPv"]["status"] == "pending" and body["existingPv"]["jobId"]
    assert set(body["meta"]["servedBy"]) == ONLINE
    # the call tree: gateway -> orchestrator -> roof (geodata, pv-detect: not checked yet, start a job), then solar (geodata)
    [orchestrator] = body["meta"]["calls"]
    roof, solar = orchestrator["calls"]
    assert (orchestrator["service"], roof["service"], solar["service"]) == ("insights-api", "roof-service", "solar-service")
    assert [(c["service"], c["status"]) for c in roof["calls"]] == [
        ("geodata-service", 200), ("pv-detect-api", 404), ("pv-detect-api", 202)]
    assert [c["path"] for c in solar["calls"]] == ["/climate"] and all(c["instance"] for c in roof["calls"])


def test_not_a_building_404(api):
    """An error of the deepest service comes back through three hops unchanged."""
    reply = api.get("/v1/insights", params=point(lat=-85))
    assert reply.status_code == 404
    assert reply.json()["error"]["code"] == "not_a_building" and reply.json()["error"]["service"] == "geodata-service"


def test_validation_422(api):
    assert api.get("/v1/insights", params={"lat": 200, "lon": 20.5}).status_code == 422
    assert api.get("/v1/insights", params={**point(), "panelId": "no-such-panel"}).json()["error"]["code"] == "unknown_panel"


def test_async_detection_job(api):
    """Process 3: the click returns at once, the detection runs in the background and arrives as an event."""
    rid = f"test-{uuid.uuid4().hex[:8]}"
    where = point(modules=2)
    first = insights(api, where, headers={"X-Request-Id": rid})
    job_id, panels = first["existingPv"]["jobId"], first["solar"]["panelsCount"]

    seen = []

    def applied():
        state = job(api, job_id)
        if not seen or seen[-1] != state["status"]:
            seen.append(state["status"])
        return state if state["applied"] else None

    done = wait_for(applied)
    order = ["requested", "running", "completed"]
    assert done["status"] == "completed" and done["worker"] and seen == [s for s in order if s in seen]

    stream = compose("exec", "-T", "redis", "redis-cli", "XRANGE", "ev:pv.detect.completed", "-", "+")
    events = [json.loads(line) for line in stream.splitlines() if line.startswith("{")]
    mine = [e for e in events if e["payload"]["job_id"] == job_id]
    assert len(mine) == 1 and mine[0]["request_id"] == rid and mine[0]["schema_version"] == 1
    assert mine[0]["payload"]["modules_count"] == 2

    after = api.post("/v1/layout", json={"buildingId": first["buildingId"]}).json()
    assert after["existingPv"] == {"status": "detected", "jobId": job_id, "modulesCount": 2}
    assert after["roof"]["obstacles"] == [{"faceIndex": 0, "kind": "existing_pv", "areaM2": 4.0}]
    assert after["solar"]["panelsCount"] == panels - 2 and after["revision"] == 3

    again = insights(api, where)                                      # the building is known now: no new job
    assert again["existingPv"] == {"status": "detected", "jobId": None, "modulesCount": 2}
    assert again["solar"]["panelsCount"] == panels - 2


def test_relayout(api):
    """Process 2: recalculation uses the session; geodata is not asked again."""
    first = insights(api, point(modules=0))
    edit = {"buildingId": first["buildingId"], "panelId": "mock-450", "addObstacles": [{"faceIndex": 1, "areaM2": 10}]}
    second = api.post("/v1/layout", json=edit).json()
    assert second["revision"] == 2 and second["solar"]["panelId"] == "mock-450"
    assert second["solar"]["panelsCount"] < first["solar"]["panelsCount"]
    assert second["roof"]["obstacles"] == [{"faceIndex": 1, "kind": "user", "areaM2": 10.0}]
    assert set(second["meta"]["servedBy"]) == {"api-gateway", "insights-api", "roof-service", "solar-service"}

    assert api.post("/v1/layout", json={"buildingId": "b-unknown"}).json()["error"]["code"] == "session_not_found"
    bad = api.post("/v1/layout", json={"buildingId": first["buildingId"], "addObstacles": [{"faceIndex": 9, "areaM2": 1}]})
    assert bad.status_code == 422 and bad.json()["error"]["service"] == "roof-service"


def test_detection_failed(api):
    first = insights(api, point(lat=85))
    done = wait_for(lambda: (state := job(api, first["existingPv"]["jobId"]))["applied"] and state)
    assert done["status"] == "failed" and "mock rule" in done["error"]
    after = api.post("/v1/layout", json={"buildingId": first["buildingId"]}).json()
    assert after["existingPv"]["status"] == "unchecked" and after["solar"]["panelsCount"] == first["solar"]["panelsCount"]


def test_idempotent_job(api):
    """A second click on the same building while the job is active does not start a second job."""
    where = point()
    first, second = insights(api, where), insights(api, where)
    assert first["existingPv"]["jobId"] == second["existingPv"]["jobId"]
    wait_for(lambda: job(api, first["existingPv"]["jobId"])["applied"])
    assert api.get("/v1/jobs/unknown").json()["error"]["code"] == "job_not_found"
