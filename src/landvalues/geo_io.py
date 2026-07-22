from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import shapefile
from pyproj import CRS, Transformer
from shapely.geometry import shape
from shapely.ops import transform


@dataclass(frozen=True)
class Feature:
    fid: int
    properties: dict[str, Any]
    geometry: Any


def read_prj(path: Path) -> CRS:
    prj_path = path.with_suffix(".prj")
    if not prj_path.exists():
        raise FileNotFoundError(f"Missing projection file: {prj_path}")
    return CRS.from_wkt(prj_path.read_text(encoding="utf-8"))


def make_transformer(source: CRS, target: CRS) -> Callable[[Any], Any]:
    if source == target:
        return lambda geom: geom
    transformer = Transformer.from_crs(source, target, always_xy=True)
    return lambda geom: transform(transformer.transform, geom)


def read_features(path: Path, target_crs: CRS | None = None) -> tuple[list[Feature], CRS]:
    source_crs = read_prj(path)
    project = make_transformer(source_crs, target_crs) if target_crs else lambda geom: geom

    reader = shapefile.Reader(str(path), encoding="utf-8")
    field_names = [field[0] for field in reader.fields[1:]]
    features: list[Feature] = []

    for idx, shape_record in enumerate(reader.iterShapeRecords()):
        props = dict(zip(field_names, shape_record.record))
        geom = shape(shape_record.shape.__geo_interface__)
        if geom.is_empty:
            continue
        features.append(Feature(fid=idx, properties=props, geometry=project(geom)))

    return features, source_crs


def first_present(props: dict[str, Any], candidates: list[str], default: Any = "") -> Any:
    for key in candidates:
        value = props.get(key)
        if value not in (None, ""):
            return value
    return default

