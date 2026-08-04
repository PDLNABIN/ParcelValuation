from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd
import geopandas as gpd

from landvalues.extract_parcel_facts import extract

def write_valued_shapefile(input_shp: Path, output_shp: Path, df: pd.DataFrame, test_parcel_id: str | None = None) -> None:
    output_shp.parent.mkdir(parents=True, exist_ok=True)
    
    print(f"Loading input file for output writing: {input_shp}")
    gdf = gpd.read_file(input_shp, engine="pyogrio")
    
    df_indexed = df.set_index("parcel_fid")
    
    if test_parcel_id:
        gdf = gdf.loc[df_indexed.index]
        
    cols = ["match_type", "rate_per_aana", "area_aana", "total_minimum_value", "source_rule_id", "reasoning"]
    for col in cols:
        gdf[col] = df_indexed[col]
        
    print(f"Writing {len(gdf)} features to {output_shp}")
    gdf.to_file(output_shp, engine="pyogrio")


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-End Pure GIS Valuation")
    parser.add_argument("--data-dir", default="data/raw/gis")
    parser.add_argument("--parcels", default="ParcelMaps.gpkg")
    parser.add_argument("--roads", default="KTM_PARCEL_ROAD.gpkg")
    parser.add_argument("--admin", default="Kathmandu.shp")
    parser.add_argument("--touch-tolerance-m", type=float, default=3.0)
    parser.add_argument("--nearest-review-m", type=float, default=30.0)
    parser.add_argument("--area-name-search-m", type=float, default=150.0)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--parcel-id", type=str, default=None, help="Process only this parcel ID (for testing)")
    
    parser.add_argument("--zones-gpkg", default="outputs/valuation_rules/valuation_zones.gpkg")
    parser.add_argument("--output-shp", default="outputs/valued_parcels/valued_parcels.gpkg")
    args = parser.parse_args()

    # 1. Extract Facts from Shapefiles in-memory
    print("Extracting parcel facts from shapefiles...")
    facts_df = extract(args)

    # 2. Load Valuation Zones
    zones_path = Path(args.zones_gpkg)
    if not zones_path.exists():
        print(f"WARNING: Valuation zones file not found at {zones_path}. Please run build_valuation_zones.py first.")
        zones_gdf = None
    else:
        print(f"Loading valuation zones from {zones_path}...")
        zones_gdf = gpd.read_file(zones_path, engine="pyogrio")
        
    # 3. Perform Spatial Join
    print("Applying spatial valuation zones to parcels...")
    
    # Convert facts_df to GeoDataFrame
    facts_gdf = gpd.GeoDataFrame(facts_df, geometry="geometry", crs=zones_gdf.crs if zones_gdf is not None else "EPSG:4326")
    
    output_rows = []
    
    if zones_gdf is not None and not zones_gdf.empty:
        # Spatial join: Left join so every parcel is retained
        joined = gpd.sjoin(facts_gdf, zones_gdf, how="left", predicate="intersects")
        
        # A parcel might intersect multiple zones. We must pick the one with the lowest priority value (1 = best)
        # Sort by priority ascending, then drop duplicates by parcel_fid
        joined = joined.sort_values(by="priority", ascending=True)
        best_matches = joined.drop_duplicates(subset="parcel_fid", keep="first")
    else:
        best_matches = facts_gdf
        
    # 4. Process Match Results
    for _, row in best_matches.iterrows():
        rate = None
        matched_by = "none"
        source_rule = ""
        reasoning = "Absolute Fallback: Parcel did not match any valuation zones."
        
        road_type = row.get("connected_road_type", "")
        
        # If we have a match (rule_id is not null)
        if "rule_id" in row and pd.notna(row["rule_id"]):
            priority = row.get("priority")
            if priority == 1:
                matched_by = "route_zone"
                match_prefix = "Route Zone"
            elif priority == 2:
                matched_by = "area_zone"
                match_prefix = "Area Zone"
            else:
                matched_by = "ward_default"
                match_prefix = "Ward Default"
                
            # Determine rate based on road type and auxiliary rates
            if road_type == "pitch" and row.get("p_rate", 0) > 0:
                rate = row["p_rate"]
                reasoning = f"{match_prefix} Match (Aux Pitch): {row.get('desc')}"
            elif road_type == "kachchi" and row.get("k_rate", 0) > 0:
                rate = row["k_rate"]
                reasoning = f"{match_prefix} Match (Aux Kachchi): {row.get('desc')}"
            elif road_type == "goreto" and row.get("g_rate", 0) > 0:
                rate = row["g_rate"]
                reasoning = f"{match_prefix} Match (Aux Goreto): {row.get('desc')}"
            else:
                rate = row.get("m_rate")
                reasoning = f"{match_prefix} Match (Main Rate): {row.get('desc')}"
                
            # Normalize rate based on the parsed unit to ensure consistency (rate_per_aana)
            unit_str = str(row.get("unit", "")).strip().lower()
            if rate and rate > 0:
                if unit_str == "sq_meter":
                    rate = rate * 31.795
                    reasoning += " (Converted from sq_meter to aana)"
                elif unit_str == "sq_ft" or unit_str == "sq_feet":
                    rate = rate * 342.25
                    reasoning += " (Converted from sq_ft to aana)"
                elif unit_str == "ropani":
                    rate = rate / 16.0
                    reasoning += " (Converted from ropani to aana)"
            
            source_rule = str(row["rule_id"])
            
        # Ultimate Fallback
        if not rate or pd.isna(rate) or rate <= 0:
            rate = 0.0
            matched_by = "absolute_fallback"
            source_rule = "none"
            reasoning = "Absolute Fallback: No zone match or rate is zero."

        area_m2 = row.get("area_m2")
        try:
            area = float(area_m2) / 31.795
        except (TypeError, ValueError):
            area = row.get("area_aana")
            
        total = ""
        try:
            if rate is not None and not pd.isna(rate) and area:
                total = round(float(rate) * float(area), 2)
        except (TypeError, ValueError):
            total = ""
            
        out_row = row.to_dict()
        out_row.update({
            "match_type": matched_by,
            "rate_per_aana": rate if rate else "",
            "area_aana": area, # Use the mathematically derived area for consistency
            "total_minimum_value": total,
            "source_rule_id": source_rule,
            "reasoning": reasoning
        })
        output_rows.append(out_row)
        
    final_df = pd.DataFrame(output_rows)

    # 5. Write out
    input_shp = Path(args.data_dir) / args.parcels
    output_shp = Path(args.output_shp)
    if args.parcel_id:
        output_shp = output_shp.parent / f"test_{args.parcel_id}_{output_shp.name}"
        
    print(f"Writing valued shapefile to {output_shp}...")
    write_valued_shapefile(input_shp, output_shp, final_df, test_parcel_id=args.parcel_id)
    
    # 6. JSON Report for transparency
    import json
    json_path = output_shp.with_suffix(".json")
    print(f"Writing valuation JSON report to {json_path}...")
    
    report_rows = []
    for row in output_rows:
        r = {
            "parcel_id": row.get("parcel_id"),
            "municipality": row.get("municipality"),
            "ward": row.get("ward"),
            "connected_road_type": row.get("connected_road_type"),
            "area_aana": row.get("area_aana"),
            "valuation": {
                "match_type": row.get("match_type"),
                "rate_per_aana": row.get("rate_per_aana"),
                "total_minimum_value": row.get("total_minimum_value"),
                "source_rule_id": row.get("source_rule_id"),
                "reasoning": row.get("reasoning")
            }
        }
        report_rows.append(r)
        
    json_path.write_text(json.dumps(report_rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Done!")

if __name__ == "__main__":
    main()
