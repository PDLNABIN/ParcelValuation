# Land Values Pipeline

This project extracts parcel facts from GIS layers and parses Nepali Malpot valuation documents into structured valuation rules/zones.

## Project Structure

```text
E:\landvalues
|-- data/
|   |-- raw/
|   |   |-- gis/                  # Source GIS layers
|   |   `-- valuation_docs/       # Source Markdown valuation documents
|-- docs/                         # Project notes and extraction prompts
|-- outputs/                      # Generated facts, parsed rules, zones, and valued parcels
|-- scripts/                      # Convenience PowerShell commands
|-- src/landvalues/               # Python package
|-- pyproject.toml
|-- README.md
`-- requirements.txt
```

## Setup

```powershell
cd E:\landvalues
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Optional editable install:

```powershell
cd E:\landvalues
.\.venv\Scripts\python.exe -m pip install -e .
```

## Extract Parcel Facts

```powershell
cd E:\landvalues
$env:PYTHONPATH="E:\landvalues\src"
.\.venv\Scripts\python.exe -m landvalues.extract_parcel_facts
```

Outputs:

- `outputs\facts\parcel_facts.csv`
- `outputs\facts\parcel_facts.xlsx`

Important fields:

- `municipality`, `ward`
- `touches_road`
- `connected_road_name`
- `connected_road_highway`
- `connected_road_type`
- `connected_road_width_m`
- `nearest_chowk_area_name`
- `needs_spatial_review`

## Parse Valuation Documents

The parser reads Markdown valuation documents from:

```text
data\raw\valuation_docs
```

Regenerate structured valuation-rule JSON using the document-specific prompts:

```powershell
cd E:\landvalues
$env:PYTHONPATH="E:\landvalues\src"
.\.venv\Scripts\python.exe -m landvalues.build_valuation_zones --refresh-cache --parse-only
```

Limit parsing to one source document or one Markdown area/section:

```powershell
.\.venv\Scripts\python.exe -m landvalues.build_valuation_zones --refresh-cache --parse-only --source-filter Tokha
.\.venv\Scripts\python.exe -m landvalues.build_valuation_zones --refresh-cache --parse-only --source-filter Manmaiju --area-filter काभ्रेस्थली
```

Output:

- `outputs\valuation_rules\parsed_rules.json`

## Build Valuation Zones

Run the valuation parser and the spatial zone builder:

```powershell
cd E:\landvalues
$env:PYTHONPATH="E:\landvalues\src"
.\.venv\Scripts\python.exe -m landvalues.build_valuation_zones --refresh-cache
```

Output:

- `outputs\valuation_rules\valuation_zones.gpkg`

## End-To-End Valuation

After building valuation zones, apply them to parcels:

```powershell
cd E:\landvalues
$env:PYTHONPATH="E:\landvalues\src"
.\.venv\Scripts\python.exe -m landvalues.end_to_end
```

Outputs:

- `outputs\valued_parcels\valued_parcels.gpkg`
- `outputs\valued_parcels\valued_parcels.json`

## Road Width Limitation

The current road layer does not contain a real width field. The extractor infers width from OSM `highway` class unless a width column is later added. Rows with inferred or missing width are marked in `spatial_review_reason` and `data_quality_flags`.

