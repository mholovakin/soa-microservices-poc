"""The "domain logic" of this proof of concept: deterministic fake numbers derived from the request.

Nothing here computes anything real. The functions are pure, so the same request always gives the same
answer on any instance.
"""
from __future__ import annotations

import hashlib
import math

PANELS = {"mock-400": {"areaM2": 2.0, "kw": 0.40}, "mock-450": {"areaM2": 2.2, "kw": 0.45}}
MODULE_AREA_M2 = 2.0


def seed_of(lat: float, lon: float) -> int:
    return int(hashlib.sha1(f"{lat:.5f},{lon:.5f}".encode()).hexdigest()[:8], 16)


def building(lat: float, lon: float) -> dict:
    seed = seed_of(lat, lon)
    return {
        "buildingId": f"b-{seed:08x}", "lat": lat, "lon": lon, "footprintAreaM2": 80 + seed % 120,
        "bbox": [round(lon - 0.0002, 5), round(lat - 0.0002, 5), round(lon + 0.0002, 5), round(lat + 0.0002, 5)],
        "imageRef": f"mock://imagery/b-{seed:08x}",
    }


def specific_yield(lat: float, lon: float) -> float:
    return 900 + seed_of(lat, lon) % 300


def roof(b: dict) -> dict:
    seed = int(b["buildingId"][2:], 16)
    n = 2 + seed % 3
    area = round(b["footprintAreaM2"] * 1.1 / n, 1)
    faces = [{"index": i, "areaM2": area, "usableAreaM2": round(area * 0.8, 1), "pitchDeg": 20 + 5 * i,
              "azimuthDeg": (seed + 90 * i) % 360} for i in range(n)]
    return {"faces": faces, "obstacles": []}


def add_obstacles(roof_: dict, obstacles: list[dict]) -> dict:
    """Return the roof with more obstacles; the usable area of a face shrinks by their area."""
    faces = [dict(f) for f in roof_["faces"]]
    for o in obstacles:
        face = faces[o["faceIndex"]]
        face["usableAreaM2"] = round(max(face["usableAreaM2"] - o["areaM2"], 0), 1)
    return {"faces": faces, "obstacles": roof_["obstacles"] + obstacles}


def evaluate(roof_: dict, panel_id: str, yield_kwh_per_kw: float) -> dict:
    panel = PANELS[panel_id]
    count = sum(math.floor(f["usableAreaM2"] / panel["areaM2"]) for f in roof_["faces"])
    capacity = round(count * panel["kw"], 2)
    energy = round(capacity * yield_kwh_per_kw)
    return {"panelId": panel_id, "panelsCount": count, "capacityKw": capacity, "yearlyEnergyKwh": energy,
            "energyRangeKwh": [round(energy * 0.85), round(energy * 1.15)], "specificYieldKwhPerKw": yield_kwh_per_kw}


def detect(bbox: list[float]) -> tuple[int, float]:
    """Modules "found" in the image: 0, 1 or 2 depending on the longitude; fails above 80 degrees north."""
    lon, lat = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    if lat > 80:
        raise ValueError("mock rule: no detection above 80 degrees north")
    count = int(abs(lon)) % 3
    return count, count * MODULE_AREA_M2
