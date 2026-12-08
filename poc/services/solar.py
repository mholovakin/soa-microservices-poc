"""solar-service: panel layout and yearly energy for a roof. Owns the panel catalogue."""
from poc.shared import mocks
from poc.shared.common import ApiError, create_app, meta
from poc.shared.discovery import call
from poc.shared.schemas import ErrorBody, EvaluateRequest, SolarResult

app = create_app("solar-service", "Panel layout and yearly energy for a roof.")


@app.post("/solar/evaluate", response_model=SolarResult, responses={422: {"model": ErrorBody}, 503: {"model": ErrorBody}})
def evaluate(request: EvaluateRequest):
    if request.panelId not in mocks.PANELS:
        raise ApiError(422, "unknown_panel", f"panelId must be one of {sorted(mocks.PANELS)}")
    yield_ = request.specificYieldKwhPerKw
    if yield_ is None:
        where = {"lat": request.lat, "lon": request.lon}
        yield_ = call("geodata-service", "GET", "/climate", params=where)["specificYieldKwhPerKw"]
    return {**mocks.evaluate(request.roof.model_dump(), request.panelId, yield_), "meta": meta()}
