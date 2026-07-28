from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import geopandas as gpd
from pyproj import CRS

@dataclass(frozen=True)
class Feature:
    fid: int
    properties: dict[str, Any]
    geometry: Any

def read_features(path: Path, target_crs: CRS | None = None) -> tuple[list[Feature], CRS]:
    print(f"Reading {path} with GeoPandas/PyOGRIO...")
    gdf = gpd.read_file(path, engine="pyogrio")
    source_crs = CRS.from_user_input(gdf.crs) if gdf.crs else None
    
    if target_crs and gdf.crs and gdf.crs != target_crs:
        print(f"Reprojecting from {source_crs} to {target_crs}...")
        gdf = gdf.to_crs(target_crs)
        
    features: list[Feature] = []
    
    geom_col = gdf.geometry
    props_df = gdf.drop(columns=[gdf.active_geometry_name])
    
    for idx, (geom, props) in enumerate(zip(geom_col, props_df.to_dict('records'))):
        if geom is None or geom.is_empty:
            continue
        features.append(Feature(fid=idx, properties=props, geometry=geom))

    return features, source_crs or target_crs

def first_present(props: dict[str, Any], candidates: list[str], default: Any = "") -> Any:
    for key in candidates:
        value = props.get(key)
        if value not in (None, ""):
            return value
    return default
