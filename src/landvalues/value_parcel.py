from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd

from landvalues.embedding import JinaEmbedder
from landvalues.rag_gemini_match import (
    call_gemini,
    clean_json_value,
    load_env_file,
    retrieve_chunks,
    verify_quote,
)


def find_parcel(facts_path: Path, parcel_id: str) -> pd.Series:
    facts = pd.read_csv(facts_path)
    matches = facts[facts["parcel_id"].astype(str).str.strip() == str(parcel_id).strip()]
    if matches.empty:
        raise ValueError(f"parcel_id {parcel_id!r} was not found in {facts_path}")
    if len(matches) > 1:
        raise ValueError(f"parcel_id {parcel_id!r} is not unique in {facts_path}")
    return matches.iloc[0]


def total_value(rate: Any, area: Any) -> float | str:
    try:
        if rate is None or pd.isna(rate):
            return ""
        return round(float(rate) * float(area), 2)
    except (TypeError, ValueError):
        return ""


def final_result(parcel_id: str, fact: pd.Series, response: dict[str, Any]) -> dict[str, Any]:
    rate = response.get("rate_per_aana")
    area = fact.get("area_aana", "")
    return {
        "parcel_id": parcel_id,
        "matched": bool(response.get("matched")),
        "valuation_rate_per_aana": rate if rate is not None else "",
        "area_aana": clean_json_value(area),
        "total_minimum_value": total_value(rate, area),
        "source_chunk_id": response.get("source_chunk_id", ""),
        "source_quote": response.get("source_quote", ""),
        "confidence": response.get("confidence", 0.0),
        "needs_review": bool(response.get("needs_review", True)),
        "reason": response.get("reason", ""),
        "parcel_facts_used": {
            "municipality": clean_json_value(fact.get("municipality", "")),
            "ward": clean_json_value(fact.get("ward", "")),
            "touches_road": clean_json_value(fact.get("touches_road", "")),
            "connected_road_name": clean_json_value(fact.get("connected_road_name", "")),
            "connected_road_type": clean_json_value(fact.get("connected_road_type", "")),
            "connected_road_width_m": clean_json_value(fact.get("connected_road_width_m", "")),
            "nearest_chowk_area_name": clean_json_value(fact.get("nearest_chowk_area_name", "")),
            "data_quality_flags": clean_json_value(fact.get("data_quality_flags", "")),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Value one parcel directly from official Nepali valuation documents (Raw Markdown approach).")
    parser.add_argument("--parcel-id", required=True)
    parser.add_argument("--facts", default="outputs/facts/parcel_facts.csv")
    parser.add_argument("--env", default=".env")
    parser.add_argument("--chroma-path", default="./chroma_db")
    parser.add_argument("--collection-name", default="valuation_docs_raw")
    parser.add_argument("--model", default="gemini-3.1-flash-lite")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--dry-run", action="store_true", help="Return retrieved candidate chunks only; do not call Gemini.")
    parser.add_argument("--include-candidates", action="store_true", help="Include retrieved chunks in the final JSON.")
    parser.add_argument("--output", default="", help="Optional path for the final JSON result. No intermediate files are written.")
    args = parser.parse_args()

    load_env_file(Path(args.env))
    fact = find_parcel(Path(args.facts), args.parcel_id)
    embedder = JinaEmbedder()
    chunks = retrieve_chunks(fact, embedder, chroma_path=args.chroma_path, collection_name=args.collection_name, top_k=args.top_k)

    if args.dry_run:
        response = {
            "matched": False,
            "reason": "dry_run_no_llm_call",
        }
    else:
        if not chunks:
            response = {"matched": False, "reason": "no_chunks_retrieved"}
        else:
            if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
                raise SystemExit("Missing Gemini API key. Put GEMINI_API_KEY in .env, then rerun.")
            from google import genai
            selection = call_gemini(genai.Client(), args.model, fact, chunks, max_retries=3)
            if not selection.get("matched"):
                response = {"matched": False, "reason": selection.get("reason", "no_match")}
            else:
                ok, verify_reason = verify_quote(selection, chunks)
                if not ok:
                    response = {
                        "matched": False,
                        "reason": f"rejected_unverifiable_llm_output:{verify_reason}",
                        "raw_llm_response": selection,
                    }
                else:
                    response = selection

    result = final_result(args.parcel_id, fact, response)
    if args.include_candidates or args.dry_run:
        result["retrieved_candidate_chunks"] = chunks

    output_text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output_text + "\n", encoding="utf-8")
    print(output_text)


if __name__ == "__main__":
    main()
