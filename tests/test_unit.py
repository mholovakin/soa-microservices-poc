"""Tests that need neither Docker nor the network."""
import pytest

from poc import export_specs
from poc.services.pv_detect import advance
from poc.shared import mocks
from poc.shared.events import EVENTS, Envelope
from poc.shared.schemas import JOB_TRANSITIONS


def test_mocks_are_deterministic():
    a, b = mocks.building(12.5, 20.5), mocks.building(12.5, 20.5)
    assert a == b
    assert mocks.building(12.50001, 20.5)["buildingId"] != a["buildingId"]
    roof = mocks.roof(a)
    assert 2 <= len(roof["faces"]) <= 4
    assert mocks.evaluate(roof, "mock-400", 1000) == mocks.evaluate(roof, "mock-400", 1000)


def test_obstacles_reduce_the_layout():
    roof = mocks.roof(mocks.building(12.5, 20.5))
    smaller = mocks.add_obstacles(roof, [{"faceIndex": 0, "kind": "user", "areaM2": 6.0}])
    assert roof["obstacles"] == []                                    # the input is not changed
    assert smaller["faces"][0]["usableAreaM2"] == roof["faces"][0]["usableAreaM2"] - 6.0
    assert mocks.evaluate(smaller, "mock-400", 1000)["panelsCount"] == mocks.evaluate(roof, "mock-400", 1000)["panelsCount"] - 3


def test_envelope_roundtrip():
    payload = {"job_id": "j1", "building_id": "b1", "reason": "x"}
    event = Envelope(event_id="e1", type="pv.detect.failed", created_at="2030-01-01T00:00:00+00:00", request_id="r1", payload=payload)
    again = Envelope.model_validate_json(event.model_dump_json())
    assert again == event and again.schema_version == 1
    assert EVENTS[again.type][0](**again.payload).model_dump() == payload
    with pytest.raises(ValueError):
        EVENTS["pv.detect.completed"][0](**payload)                   # a payload of another event does not pass


def test_job_state_machine():
    job = {"jobId": "j1", "buildingId": "b1", "status": "requested"}
    running = advance(job, "running", worker="w1")
    assert (running["status"], running["worker"]) == ("running", "w1")
    assert advance(running, "completed")["status"] == "completed"
    for status, allowed in JOB_TRANSITIONS.items():
        for target in set(JOB_TRANSITIONS) - allowed:
            with pytest.raises(ValueError):
                advance({**job, "status": status}, target)


def test_specs_build():
    for service, module in export_specs.REST.items():
        spec = export_specs.openapi(module)
        assert spec["openapi"].startswith("3.1") and spec["info"]["title"] == service and spec["paths"]
    gateway = export_specs.openapi("gateway")
    assert "APIKeyHeader" in gateway["components"]["securitySchemes"]
    assert {"401", "429"} <= set(gateway["paths"]["/v1/insights"]["get"]["responses"])
    events = export_specs.asyncapi()
    assert set(events["channels"]) == set(EVENTS)
