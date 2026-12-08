"""What happens when instances appear and disappear. These tests scale, stop and start containers."""
import time

import pytest

from conftest import compose, point, restore, wait_for

pytestmark = pytest.mark.resilience


@pytest.fixture(autouse=True)
def back_to_normal():
    yield
    restore()


def get(api, where):
    return api.get("/v1/insights", params=where)


def job(api, job_id):
    return api.get(f"/v1/jobs/{job_id}").json()


def test_scale_and_discovery(api):
    """New instances are found by name with no change of configuration, and the load is shared."""
    compose("up", "-d", "--wait", "--no-recreate", "--scale", "solar-service=3")
    assert len(api.get("/v1/system/discovery").json()["solar-service"]) == 3
    instances = [get(api, point()).json()["meta"]["servedBy"]["solar-service"] for _ in range(12)]
    assert sorted(instances.count(i) for i in set(instances)) == [4, 4, 4]

    compose("up", "-d", "--wait", "--no-recreate", "--scale", "solar-service=1")
    assert len(api.get("/v1/system/discovery").json()["solar-service"]) == 1
    assert all(get(api, point()).status_code == 200 for _ in range(4))


def test_worker_competing_consumers(api):
    """Two workers share one consumer group: every job is done once, by one of them."""
    compose("up", "-d", "--wait", "--no-recreate", "--scale", "pv-detect-worker=2")
    time.sleep(1.5)                                                   # the new worker joins the group
    jobs = [get(api, point()).json()["existingPv"]["jobId"] for _ in range(6)]
    done = [wait_for(lambda j=j: (state := job(api, j))["applied"] and state) for j in jobs]
    assert all(state["status"] == "completed" for state in done)
    assert len({state["worker"] for state in done}) == 2


def test_pv_detect_down_degrades(api):
    """pv-detect is optional: without it the click still answers, marked as unchecked."""
    compose("stop", "pv-detect-api")
    started = time.monotonic()
    reply = get(api, point())
    assert reply.status_code == 200 and time.monotonic() - started < 3
    assert reply.json()["existingPv"] == {"status": "unchecked", "jobId": None, "modulesCount": None}
    assert reply.json()["solar"]["panelsCount"] > 0


def test_worker_down_job_buffered(api):
    """With no worker the job waits in the stream and is done when a worker comes back."""
    compose("stop", "pv-detect-worker")
    reply = get(api, point()).json()
    job_id = reply["existingPv"]["jobId"]
    time.sleep(2)
    assert job(api, job_id)["status"] == "requested"
    compose("start", "pv-detect-worker")
    assert wait_for(lambda: (state := job(api, job_id))["applied"] and state)["status"] == "completed"


def test_core_service_down_503(api):
    """solar-service is required: its absence is reported at once and it is found again without restarts."""
    compose("stop", "solar-service")
    started = time.monotonic()
    reply = get(api, point())
    assert reply.status_code == 503 and time.monotonic() - started < 5
    assert reply.json()["error"] == {"code": "dependency_unavailable", "message": "solar-service is unavailable",
                                     "service": "solar-service", "requestId": reply.headers["X-Request-Id"]}
    compose("up", "-d", "--wait", "--no-recreate")
    assert get(api, point()).status_code == 200
