# Land Values Pipeline

This project provides an automated pipeline to extract parcel facts from GIS layers and parse Nepali Malpot valuation documents (PDFs and Markdown) into structured valuation rules and spatial zones.

## Project Structure

```text
E:\landvalues
|-- data/
|   |-- raw/
|   |   |-- gis/                  # Source GIS layers
|   |   |-- valuation_docs/
|   |       |-- pdf/              # Source PDF valuation documents
|   |       `-- md/               # Intermediate Markdown valuation documents
|-- docs/                         # Project notes, rules, and extraction prompts
|-- outputs/                      # Generated facts, parsed rules, zones, and valued parcels
|-- src/landvalues/               # Python package (CLI and pipeline modules)
|-- pyproject.toml
|-- README.md
`-- requirements.txt
```

## Setup & Installation

You need Python 3.12+ and `pip`. A `.env` file should contain your `GEMINI_API_KEY` and `CHANDRA_API_KEY`.

1. **Set up a virtual environment and install dependencies**:
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

2. **Install the package in editable mode**:
This will install the `landvalues` CLI tool into your environment.
```powershell
pip install -e .
```

## Usage: The `landvalues` CLI

The `landvalues` CLI is designed to run the **entire pipeline end-to-end** in one command. It will:
1. Process PDFs using Chandra OCR to extract text.
2. Parse the text using Gemini to build structured valuation rules.
3. Generate the spatial valuation zones.
4. Assign the final land values to your parcel geometries.

```powershell
# Display help and available options
landvalues --help
```

### Run the End-to-End Pipeline

Just point the tool at your directory of PDFs (or a specific file):

```powershell
landvalues data/raw/valuation_docs/pdf --gemini-key YOUR_KEY --chandra-key YOUR_KEY
```
*(If your keys are already in the `.env` file, you can omit the key flags).*

**Outputs**:
A new timestamped folder will be created in `outputs/valuation_rules/` containing:
- `*_merged_rules.json`: The extracted structured rules.
- `*_zones.gpkg`: The intermediate spatial valuation zones.
- `*_Valued_Parcels.gpkg`: The final parcels with all values assigned!

### Optional: Extract Parcel Facts Only

If you only need to extract spatial facts (e.g., roads, intersections) from your GIS layers without running the valuation matching:

```powershell
python -m landvalues.extract_parcel_facts
```

*Outputs*:
- `outputs/facts/parcel_facts.csv`
- `outputs/facts/parcel_facts.xlsx`

## Notes on Road Width Limitation

The current road layer does not contain a real width field. The extractor infers width from the OSM `highway` class unless a width column is later added. Rows with inferred or missing width are marked in `spatial_review_reason` and `data_quality_flags`.
