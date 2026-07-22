from __future__ import annotations

from typing import Any


HIGHWAY_RANK = {
    "motorway": 100,
    "trunk": 95,
    "primary": 90,
    "secondary": 80,
    "tertiary": 70,
    "unclassified": 55,
    "residential": 50,
    "living_street": 45,
    "service": 40,
    "track": 25,
    "pedestrian": 20,
    "path": 15,
    "footway": 10,
    "steps": 5,
}

INFERRED_WIDTH_M = {
    "motorway": 14.0,
    "trunk": 12.0,
    "primary": 10.0,
    "secondary": 8.0,
    "tertiary": 6.0,
    "unclassified": 4.5,
    "residential": 4.0,
    "living_street": 4.0,
    "service": 3.5,
    "track": 3.0,
    "pedestrian": 2.0,
    "path": 1.5,
    "footway": 1.5,
    "steps": 1.0,
}

WIDTH_KEYS = [
    "width",
    "road_width",
    "road_wid",
    "road_wid_1",
    "road_wid_2",
    "road_wid_3",
]


def text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def parse_width_m(props: dict[str, Any]) -> tuple[float | None, str]:
    for key in WIDTH_KEYS:
        raw = text(props.get(key))
        if not raw:
            continue
        normalized = raw.lower().replace("meters", "").replace("meter", "").replace("m", "")
        normalized = normalized.replace(" ", "")
        try:
            return float(normalized), key
        except ValueError:
            continue

    highway = text(props.get("highway")).lower()
    if highway in INFERRED_WIDTH_M:
        return INFERRED_WIDTH_M[highway], "inferred_from_osm_highway"
    return None, ""


def classify_road_type(props: dict[str, Any]) -> str:
    highway = text(props.get("highway")).lower()
    surface = text(props.get("surface")).lower()

    if highway in {"path", "footway", "steps", "pedestrian"}:
        return "goreto"
    if surface in {"unpaved", "gravel", "ground", "dirt", "earth", "mud", "sand"}:
        return "kachchi"
    if surface in {"asphalt", "paved", "concrete", "concrete:plates", "sett", "paving_stones"}:
        return "pitch"
    if highway in {"motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified"}:
        return "pitch_unknown_surface"
    if highway in {"service", "track"}:
        return "kachchi_or_service"
    return "unknown"


def road_rank(props: dict[str, Any]) -> int:
    return HIGHWAY_RANK.get(text(props.get("highway")).lower(), 0)


def road_label(props: dict[str, Any]) -> str:
    for key in ["name", "ref", "full_id", "osm_id"]:
        value = text(props.get(key))
        if value:
            return value
    return "unnamed_road"

