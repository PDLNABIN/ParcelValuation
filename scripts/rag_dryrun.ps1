Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
$env:PYTHONPATH = Join-Path $ProjectRoot "src"
& (Join-Path $ProjectRoot ".venv\Scripts\python.exe") -m landvalues.rag_gemini_match --dry-run --output outputs\values\rag\parcel_values_rag_dryrun.csv --xlsx outputs\values\rag\parcel_values_rag_dryrun.xlsx --candidates-output outputs\audit\rag_candidate_groups_dryrun.csv @args
