"""Clip valuation zones to parcel map boundaries."""

import geopandas as gpd
from pathlib import Path
import time
import fiona

def clip_valuation_zones(val_gpkg: str, parcel_gpkg: str, out_gpkg: str):
    print(f"Loading parcel map from {parcel_gpkg}...")
    start = time.time()
    parcels = gpd.read_file(parcel_gpkg)
    print(f"Loaded {len(parcels)} parcels in {time.time()-start:.2f}s")
    
    print("Creating clipping mask from parcels (this may take a while)...")
    start = time.time()
    # Using union_all()
    mask = parcels.geometry.union_all()
    print(f"Created mask in {time.time()-start:.2f}s")
    
    print("Projecting mask to EPSG:4326...")
    mask_gdf = gpd.GeoDataFrame({'geometry': [mask]}, crs=parcels.crs)
    mask_gdf = mask_gdf.to_crs(epsg=4326)
    
    print(f"Loading valuation zones from {val_gpkg}...")
    layers = fiona.listlayers(val_gpkg)
    
    for layer in layers:
        print(f"\nProcessing layer: {layer}")
        zones = gpd.read_file(val_gpkg, layer=layer)
        if zones.empty:
            continue
            
        print(f"Clipping {len(zones)} features...")
        start = time.time()
        clipped = gpd.clip(zones, mask_gdf)
        print(f"Clipped to {len(clipped)} features in {time.time()-start:.2f}s")
        
        out_path = Path(out_gpkg)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        clipped.to_file(out_path, driver="GPKG", layer=layer)
        print(f"Saved layer {layer} to {out_gpkg}")

if __name__ == "__main__":
    val_gpkg = "outputs/valuation_rules/valuation_zones.gpkg"
    parcel_gpkg = "data/raw/gis/ParcelMaps.gpkg"
    out_gpkg = "outputs/valuation_rules/valuation_zones_clipped.gpkg"
    
    clip_valuation_zones(val_gpkg, parcel_gpkg, out_gpkg)
