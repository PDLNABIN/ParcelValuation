"""Assign valuation rates to parcels using cadastral road network widths."""

import geopandas as gpd
from pathlib import Path
import time
import pandas as pd
import numpy as np

def assign_values_to_parcels(
    parcel_gpkg: str, 
    val_gpkg: str, 
    road_gpkg: str,
    out_gpkg: str
):
    print(f"Loading cadastral roads from {road_gpkg}...")
    start = time.time()
    real_roads = gpd.read_file(road_gpkg)
    print(f"Loaded {len(real_roads)} roads in {time.time()-start:.2f}s")
    
    # 1. Fill missing widths with a fallback (e.g. 4 meters)
    real_roads['road_width'] = real_roads['road_width'].fillna(4.0)
    
    print(f"Loading valuation zones from {val_gpkg}...")
    try:
        val_lines = gpd.read_file(val_gpkg, layer="valuation_linestrings")
        val_lines = val_lines.to_crs(real_roads.crs)
    except Exception:
        val_lines = gpd.GeoDataFrame()
        
    try:
        val_polys = gpd.read_file(val_gpkg, layer="valuation_polygons")
        val_polys = val_polys.to_crs(real_roads.crs)
    except Exception:
        val_polys = gpd.GeoDataFrame()
        
    # 2. Transfer valuation rates to real roads
    # Buffer val_lines by 15m just to intersect them with real roads
    if not val_lines.empty:
        val_lines_buf = val_lines.copy()
        val_lines_buf['geometry'] = val_lines_buf.geometry.buffer(100.0)
        
        # Spatial join real roads to valuation lines
        real_roads_valued = gpd.sjoin(real_roads, val_lines_buf, how='inner', predicate='intersects')
        
        # Drop index_right from the first spatial join so the second join doesn't crash
        if 'index_right' in real_roads_valued.columns:
            real_roads_valued = real_roads_valued.drop(columns=['index_right'])
        if 'index_left' in real_roads_valued.columns:
            real_roads_valued = real_roads_valued.drop(columns=['index_left'])
        
        # Keep highest rate if a real road intersects multiple valuation lines
        def get_width_rate(row):
            w = float(row.get('road_width', 4.0))
            rate = 0.0
            
            # First try direct width rates (if the rule provided them)
            if w > 8:
                rate = float(row.get('w_above8', 0.0) or 0.0)
            if w > 6 and rate == 0.0:
                rate = float(row.get('w_6to8', 0.0) or 0.0)
            if w >= 4 and rate == 0.0:
                rate = float(row.get('w_4to6', 0.0) or 0.0)
            if rate == 0.0:
                rate = float(row.get('w_below4', 0.0) or 0.0)
            
            # Fallback: Generate surface type from width
            if rate == 0.0:
                m_r = float(row.get('m_rate', 0.0) or 0.0)
                p_r = float(row.get('p_rate', 0.0) or 0.0)
                k_r = float(row.get('k_rate', 0.0) or 0.0)
                g_r = float(row.get('g_rate', 0.0) or 0.0)
                
                if w >= 8:
                    rate = m_r if m_r > 0 else p_r
                elif w >= 6:
                    rate = p_r if p_r > 0 else (m_r if m_r > 0 else k_r)
                elif w >= 4:
                    rate = k_r if k_r > 0 else p_r
                else:
                    rate = g_r if g_r > 0 else k_r
            
            # Absolute fallback to max surface rate if still 0
            if rate == 0.0:
                rate_cols = ['m_rate', 'p_rate', 'k_rate', 'g_rate']
                valid_cols = [c for c in rate_cols if c in row]
                if valid_cols:
                    rate = row[valid_cols].max()
            return rate
            
        real_roads_valued['max_rate'] = real_roads_valued.apply(get_width_rate, axis=1)
        real_roads_valued = real_roads_valued.sort_values('max_rate', ascending=False)
        real_roads_valued = real_roads_valued[~real_roads_valued.index.duplicated(keep='first')]
        
        # Now create the exact frontage buffer: (road_width / 2) + 1.0 meters
        # This reaches just beyond the road corridor to touch the fronting parcels
        frontage_dist = (real_roads_valued['road_width'] / 2.0) + 1.0
        real_roads_valued['geometry'] = real_roads_valued.geometry.buffer(frontage_dist)
        
        priority_zones = real_roads_valued
    else:
        priority_zones = gpd.GeoDataFrame()
        
    print(f"Created {len(priority_zones)} precise frontage zones based on road width.")

    print(f"Loading parcel map from {parcel_gpkg}...")
    start = time.time()
    parcels = gpd.read_file(parcel_gpkg)
    print(f"Loaded {len(parcels)} parcels in {time.time()-start:.2f}s")
    parcel_crs = parcels.crs

    print("Creating empty columns in parcels...")
    parcels["val_rate"] = 0.0
    parcels["val_type"] = ""
    parcels["val_desc"] = ""
    parcels["val_source"] = ""
    
    # --- CHUNKING LOGIC ---
    chunk_size = 25000
    num_chunks = int(np.ceil(len(parcels) / chunk_size))
    print(f"Splitting 565k parcels into {num_chunks} chunks of {chunk_size} to prevent memory crashes...")
    
    processed_chunks = []
    
    for i in range(num_chunks):
        start_idx = i * chunk_size
        end_idx = min((i + 1) * chunk_size, len(parcels))
        chunk = parcels.iloc[start_idx:end_idx].copy()
        
        print(f"\n--- Processing Chunk {i+1}/{num_chunks} ({len(chunk)} parcels) ---")
        chunk_start = time.time()
        
        # 3. Join chunk to frontage zones
        if not priority_zones.empty:
            joined = gpd.sjoin(chunk, priority_zones, how="inner", predicate="intersects")
            if not joined.empty:
                joined = joined.sort_values('max_rate', ascending=False)
                best_matches = joined[~joined.index.duplicated(keep='first')]
                
                chunk.loc[best_matches.index, "val_rate"] = best_matches['max_rate']
                chunk.loc[best_matches.index, "val_type"] = "Road Frontage"
                chunk.loc[best_matches.index, "val_desc"] = best_matches['desc']
                chunk.loc[best_matches.index, "val_source"] = "Cadastral Road Width"
                print(f"  Assigned rates to {len(best_matches)} parcels via precise road frontages.")
        
        # 4. Join unvalued parcels in chunk to polygons
        unvalued_mask = chunk["val_rate"] == 0.0
        unvalued_chunk = chunk[unvalued_mask]
        
        if not unvalued_chunk.empty and not val_polys.empty:
            joined_poly = gpd.sjoin(unvalued_chunk, val_polys, how="inner", predicate="intersects")
            if not joined_poly.empty:
                def get_no_road_rate(row):
                    rate = float(row.get('no_rd', 0.0) or 0.0)
                    if rate == 0.0:
                        rates = [float(row.get(c, 0.0) or 0.0) for c in ['m_rate', 'p_rate', 'k_rate', 'g_rate'] if float(row.get(c, 0.0) or 0.0) > 0]
                        rate = min(rates) if rates else 0.0
                    return rate
                    
                joined_poly['max_poly_rate'] = joined_poly.apply(get_no_road_rate, axis=1)
                
                if 'priority' in joined_poly.columns:
                    joined_poly = joined_poly.sort_values(['priority', 'max_poly_rate'], ascending=[False, False])
                else:
                    joined_poly = joined_poly.sort_values('max_poly_rate', ascending=False)
                    
                best_poly_matches = joined_poly[~joined_poly.index.duplicated(keep='first')]
                
                chunk.loc[best_poly_matches.index, "val_rate"] = best_poly_matches['max_poly_rate']
                chunk.loc[best_poly_matches.index, "val_type"] = "Area/Ward Polygon"
                chunk.loc[best_poly_matches.index, "val_desc"] = best_poly_matches['desc']
                chunk.loc[best_poly_matches.index, "val_source"] = "Polygon"
                
                print(f"  Assigned rates to {len(best_poly_matches)} parcels via polygons.")
        
        processed_chunks.append(chunk)
        print(f"  Chunk {i+1} finished in {time.time()-chunk_start:.2f}s")
        
    print("\nMerging all chunks back together...")
    parcels = pd.concat(processed_chunks, ignore_index=True)
    parcels = gpd.GeoDataFrame(parcels, crs=parcel_crs)

    missing = len(parcels[parcels["val_rate"] == 0.0])
    print(f"Assignment complete! {missing} parcels remain without any valuation data.")
    
    out_path = Path(out_gpkg)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Saving fully valued parcels to {out_gpkg}...")
    parcels.to_file(out_path, driver="GPKG", layer="valued_parcels")
    print("Done!")

if __name__ == "__main__":
    assign_values_to_parcels(
        parcel_gpkg="data/raw/gis/ParcelMaps.gpkg",
        val_gpkg="outputs/valuation_rules/valuation_zones.gpkg",
        road_gpkg="data/raw/gis/KTM_PARCEL_ROAD.gpkg",
        out_gpkg="outputs/valuation_rules/Valued_Parcels_Precise.gpkg"
    )
