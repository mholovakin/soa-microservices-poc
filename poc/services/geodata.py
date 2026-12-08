"""geodata-service: the only source of buildings, images and climate for the other services."""
from fastapi import Query

from poc.shared import mocks
from poc.shared.common import ApiError, create_app, meta
from poc.shared.schemas import Building, Climate, ErrorBody

app = create_app("geodata-service", "Buildings, image references and climate.")
LAT, LON = Query(ge=-90, le=90), Query(ge=-180, le=180)


@app.get("/buildings/closest", response_model=Building, responses={404: {"model": ErrorBody}})
def closest_building(lat: float = LAT, lon: float = LON):
    if lat < -80:
        raise ApiError(404, "not_a_building", "mock rule: there are no buildings below 80 degrees south")
    return {**mocks.building(lat, lon), "meta": meta()}


@app.get("/climate", response_model=Climate)
def climate(lat: float = LAT, lon: float = LON):
    return {"specificYieldKwhPerKw": mocks.specific_yield(lat, lon), "meta": meta()}
