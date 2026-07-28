from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

import pandas as pd
from pyproj import CRS
from shapely.strtree import STRtree

from landvalues.geo_io import Feature, first_present, read_features
from landvalues.road_logic import classify_road_type, parse_width_m, road_label, road_rank


def nearest_index(tree: STRtree, geom: Any) -> int | None:
    result = tree.nearest(geom)
    if result is None:
        return None
    return int(result)


def best_touching_road(parcel_geom: Any, roads: list[Feature], road_tree: STRtree, tolerance_m: float) -> tuple[Feature | None, float | None, int]:
    search_geom = parcel_geom.buffer(tolerance_m)
    candidate_ids = [int(i) for i in road_tree.query(search_geom)]
    touching: list[tuple[int, float, Feature]] = []
    for idx in candidate_ids:
        road = roads[idx]
        distance = parcel_geom.distance(road.geometry)
        if distance <= tolerance_m:
            touching.append((road_rank(road.properties), distance, road))

    if not touching:
        return None, None, 0

    touching.sort(key=lambda item: (-item[0], item[1], road_label(item[2].properties)))
    best = touching[0]
    return best[2], best[1], len(touching)


def assign_admin(parcel_geom: Any, admins: list[Feature]) -> Feature | None:
    point = parcel_geom.representative_point()
    for admin in admins:
        if admin.geometry.contains(point) or admin.geometry.touches(point):
            return admin

    best_admin = None
    best_area = 0.0
    for admin in admins:
        if not parcel_geom.intersects(admin.geometry):
            continue
        area = parcel_geom.intersection(admin.geometry).area
        if area > best_area:
            best_area = area
            best_admin = admin
    return best_admin


def nearest_intersection_like_road(parcel_geom: Any, roads: list[Feature], road_tree: STRtree, max_distance_m: float = 100.0) -> tuple[str, float | None]:
    point = parcel_geom.representative_point()
    search_geom = point.buffer(max_distance_m)
    candidate_ids = [int(i) for i in road_tree.query(search_geom)]
    
    named: list[tuple[float, str]] = []
    for idx in candidate_ids:
        road = roads[idx]
        name = str(road.properties.get("name") or "").strip()
        if not name:
            continue
        distance = point.distance(road.geometry)
        if distance <= max_distance_m:
            named.append((distance, name))
    if not named:
        return "", None
    named.sort(key=lambda item: item[0])
    return named[0][1], named[0][0]


def yes_no(value: bool) -> str:
    return "true" if value else "false"


def extract(args: argparse.Namespace) -> pd.DataFrame:
    data_dir = Path(args.data_dir)
    parcel_path = data_dir / args.parcels
    road_path = data_dir / args.roads
    admin_path = data_dir / args.admin

    parcels, parcel_crs = read_features(parcel_path)
    roads, _ = read_features(road_path, target_crs=parcel_crs)
    admins, _ = read_features(admin_path, target_crs=parcel_crs)

    road_tree = STRtree([feature.geometry for feature in roads])
    rows: list[dict[str, Any]] = []

    for offset, parcel in enumerate(parcels, start=1):
        parcel_id_val = first_present(parcel.properties, ["parcel_id", "fid"], parcel.fid)
        if getattr(args, "parcel_id", None) is not None:
            if str(parcel_id_val).strip() != str(args.parcel_id).strip():
                continue

        admin = assign_admin(parcel.geometry, admins)
        touched_road, touched_distance, touch_count = best_touching_road(parcel.geometry, roads, road_tree, args.touch_tolerance_m)

        nearest_road = None
        nearest_distance = None
        nearest_id = nearest_index(road_tree, parcel.geometry)
        if nearest_id is not None:
            nearest_road = roads[nearest_id]
            nearest_distance = parcel.geometry.distance(nearest_road.geometry)

        connected_road = touched_road or nearest_road
        connected_distance = touched_distance if touched_road else nearest_distance
        connected_props = connected_road.properties if connected_road else {}
        width_m, width_source = parse_width_m(connected_props)
        nearest_area_name, area_distance = nearest_intersection_like_road(parcel.geometry, roads, road_tree, args.area_name_search_m)

        parcel_props = parcel.properties
        admin_props = admin.properties if admin else {}
        area_aana = first_present(parcel_props, ["area_aana"])
        rate_area_aana = area_aana if area_aana not in ("", None) else (parcel.geometry.area / 31.795)

        spatial_review_reason = review_reason(admin, nearest_distance, args.nearest_review_m)
        quality_flags = data_quality_flags(admin, nearest_distance, args.nearest_review_m, width_source)

        rows.append(
            {
                "parcel_fid": parcel.fid,
                "parcel_id": first_present(parcel_props, ["parcel_id", "fid"], parcel.fid),
                "area_m2": first_present(parcel_props, ["area_m2"], round(parcel.geometry.area, 4)),
                "area_aana": rate_area_aana,
                "municipality": first_present(admin_props, ["Mun_Name", "municipality", "MUNICIPAL"]),
                "mun_type": first_present(admin_props, ["Mun_Type"]),
                "district": first_present(admin_props, ["District"]),
                "ward": first_present(admin_props, ["Ward_No", "ward"]),
                "parcel_class": first_present(parcel_props, ["feature_cl", "class", "Category_1"]),
                "touches_road": yes_no(touched_road is not None),
                "touching_road_count": touch_count,
                "connected_road_name": road_label(connected_props) if connected_road else "",
                "connected_road_osm_id": first_present(connected_props, ["osm_id", "full_id"]),
                "connected_road_highway": first_present(connected_props, ["highway"]),
                "connected_road_surface": first_present(connected_props, ["surface"]),
                "connected_road_type": classify_road_type(connected_props) if connected_road else "no_road",
                "connected_road_width_m": width_m if width_m is not None else "",
                "connected_road_width_source": width_source,
                "connected_road_distance_m": round(connected_distance, 3) if connected_distance is not None and math.isfinite(connected_distance) else "",
                "nearest_road_name": road_label(nearest_road.properties) if nearest_road else "",
                "nearest_road_highway": first_present(nearest_road.properties, ["highway"]) if nearest_road else "",
                "nearest_road_distance_m": round(nearest_distance, 3) if nearest_distance is not None and math.isfinite(nearest_distance) else "",
                "nearest_chowk_area_name": nearest_area_name,
                "nearest_chowk_area_distance_m": round(area_distance, 3) if area_distance is not None else "",
                "needs_spatial_review": yes_no(bool(spatial_review_reason)),
                "spatial_review_reason": spatial_review_reason,
                "data_quality_flags": quality_flags,
                "geometry": parcel.geometry,
            }
        )

        if args.limit and offset >= args.limit:
            break

    return pd.DataFrame(rows)


def review_reason(admin: Feature | None, nearest_distance: float | None, nearest_review_m: float) -> str:
    reasons: list[str] = []
    if admin is None:
        reasons.append("no_admin_boundary_match")
    if nearest_distance is not None and nearest_distance > nearest_review_m:
        reasons.append("nearest_road_far")
    return ";".join(reasons)


def data_quality_flags(admin: Feature | None, nearest_distance: float | None, nearest_review_m: float, width_source: str) -> str:
    reasons: list[str] = []
    review = review_reason(admin, nearest_distance, nearest_review_m)
    if review:
        reasons.extend(review.split(";"))
    if width_source == "inferred_from_osm_highway":
        reasons.append("road_width_inferred")
    elif not width_source:
        reasons.append("road_width_missing")
    return ";".join(reasons)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract GIS facts needed for parcel valuation.")
    parser.add_argument("--data-dir", default="data/raw/gis")
    parser.add_argument("--parcels", default="ParcelMaps.gpkg")
    parser.add_argument("--roads", default="KTM_PARCEL_ROAD.gpkg")
    parser.add_argument("--admin", default="Kathmandu.shp")
    parser.add_argument("--output", default="outputs/facts/parcel_facts.csv")
    parser.add_argument("--xlsx", default="outputs/facts/parcel_facts.xlsx")
    parser.add_argument("--touch-tolerance-m", type=float, default=3.0)
    parser.add_argument("--nearest-review-m", type=float, default=30.0)
    parser.add_argument("--area-name-search-m", type=float, default=150.0)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    df = extract(args)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    df_csv = df.drop(columns=["geometry"])
    df_csv.to_csv(output, index=False, encoding="utf-8-sig")
    if args.xlsx:
        xlsx = Path(args.xlsx)
        xlsx.parent.mkdir(parents=True, exist_ok=True)
        df_csv.to_excel(xlsx, index=False)
    print(f"Wrote {len(df):,} parcel fact rows to {output}")


if __name__ == "__main__":
    main()

