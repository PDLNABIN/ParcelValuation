# Structure Notes

The project now separates durable inputs from generated outputs.

- `data/raw/gis`: source GIS layers. Keep shapefile sidecar files together with the same basename.
- `data/raw/valuation_docs`: source Markdown valuation documents.
- `rules/raw`: extracted but unreviewed rule rows.
- `rules/templates`: CSV schemas and examples.
- `rules/normalized`: reviewed valuation rules used by deterministic matching.
- `outputs/facts`: parcel fact extraction results.
- `outputs/values`: final valuation outputs.
- `outputs/audit`: candidate/review tables that explain matching decisions.
- `outputs/cache`: API/LLM cache files that can be regenerated.

Generated folders are ignored by git by default. If a specific output becomes an official deliverable, copy it to a reviewed location or adjust `.gitignore` intentionally.
