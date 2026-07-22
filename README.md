# Land Values Pipeline

This project extracts parcel facts from GIS layers and prepares auditable land valuation matches from rule tables and valuation documents.

## Project Structure

```text
E:\landvalues
|-- data/
|   |-- raw/
|   |   |-- gis/                  # Source shapefiles and GIS sidecar files
|   |   `-- valuation_docs/       # Markdown valuation documents to parse
|-- docs/                         # Project notes and structure docs
|-- outputs/
|   |-- facts/                    # Extracted parcel fact tables
|   |-- values/                   # Rule and RAG valuation outputs
|   |-- audit/                    # Candidate/review tables
|   `-- cache/                    # LLM cache files
|-- rules/
|   |-- raw/                      # First-pass extracted rule tables
|   |-- normalized/               # Reviewed valuation_rules.csv lives here
|   `-- templates/                # Rule schemas/templates
|-- scripts/                      # Convenience PowerShell commands
|-- src/landvalues/               # Python package
|-- .gitignore
|-- pyproject.toml
|-- README.md
`-- requirements.txt
```

## Data Expected

Current input GIS layers are in `data/raw/gis`:

- `parcels.shp`
- `roads.shp`
- `admin_boundaries_kathmandu.shp`

The layers use different coordinate systems, so the extractor reprojects roads and admin boundaries into the parcel CRS before spatial matching.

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

## Road Width Limitation

The current road layer does not contain a real width field. The extractor therefore infers width from OSM `highway` class unless a width column is later added. Rows with inferred or missing width are marked in `spatial_review_reason` and `data_quality_flags`.

## Match Values With Reviewed Rules

Create a reviewed valuation rule file at:

```text
rules\normalized\valuation_rules.csv
```

Use `rules\templates\valuation_rules_template.csv` as the starting schema.

Then run:

```powershell
cd E:\landvalues
$env:PYTHONPATH="E:\landvalues\src"
.\.venv\Scripts\python.exe -m landvalues.match_values
```

Outputs:

- `outputs\values\parcel_values.csv`
- `outputs\values\parcel_values.xlsx`

## RAG + Gemini Valuation Matching

This path treats `data/raw/valuation_docs` as the official source of valuation information. Each run rebuilds `rules/raw/raw_valuation_rules.csv` from the Nepali Markdown documents, uses parcel GIS facts as the query, retrieves candidate official rule rows with BM25/RAG, and asks Gemini to choose only from those cited candidates with structured JSON.

Set your key first:

```powershell
$env:GEMINI_API_KEY="YOUR_KEY"
```

Dry-run retrieval without LLM calls:

```powershell
cd E:\landvalues
$env:PYTHONPATH="E:\landvalues\src"
.\.venv\Scripts\python.exe -m landvalues.rag_gemini_match --dry-run --limit-groups 20 --output outputs\values\rag\parcel_values_rag_dryrun.csv --xlsx outputs\values\rag\parcel_values_rag_dryrun.xlsx --candidates-output outputs\audit\rag_candidate_groups_dryrun.csv
```

Run Gemini on all parcel fact groups:

```powershell
cd E:\landvalues
$env:PYTHONPATH="E:\landvalues\src"
.\.venv\Scripts\python.exe -m landvalues.rag_gemini_match --model gemini-3.1-flash-lite
```

Useful options:

- `--limit-groups 50` tests only the first 50 unique parcel signatures.
- `--source-filter Kalanki` restricts retrieval to rules from files whose names contain `Kalanki`.
- `--top-k 15` controls how many candidate valuation rules go to Gemini.

Outputs:

- `outputs\values\rag\parcel_values_rag.csv`
- `outputs\values\rag\parcel_values_rag.xlsx`
- `outputs\audit\rag_candidate_groups.csv`
- `outputs\cache\rag_gemini_cache.jsonl`

## Extract Raw Rules From Markdown Valuation Documents

Put `.md` valuation documents in:

```text
data\raw\valuation_docs
```

Then run:

```powershell
cd E:\landvalues
$env:PYTHONPATH="E:\landvalues\src"
.\.venv\Scripts\python.exe -m landvalues.extract_raw_rules
```

This produces `rules\raw\raw_valuation_rules.csv` with:

- `source_file`
- `section_heading`
- `parent_heading`
- `raw_condition`
- `raw_rate_text`
- `rate_per_aana`

Use this as the reviewable intermediate table before creating the final normalized `valuation_rules.csv`. Nepali currency formats such as `।००`, `/००`, and `/-` are parsed as rupee formatting; OCR-looking all-digit rates that need trailing-zero correction are marked in `rate_parse_note`.

## Recommended Flow

1. Keep original GIS and valuation documents in `data/raw`.
2. Run fact extraction to produce `outputs/facts`.
3. Extract raw valuation rules into `rules/raw`.
4. Review and normalize rules into `rules/normalized/valuation_rules.csv`.
5. Run `match_values` for deterministic matching or `rag_gemini_match` for assisted matching.
6. Keep candidate tables in `outputs/audit` for review.


