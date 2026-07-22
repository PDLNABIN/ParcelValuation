from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
from typing import Any

import pandas as pd
import shapefile
from tqdm import tqdm

from landvalues.chunking import chunk_all
from landvalues.embedding import JinaEmbedder, index_chunks
from landvalues.extract_parcel_facts import extract
from landvalues.rag_gemini_match import (
    append_cache,
    build_group_table,
    build_primary_query,
    build_fallback_query,
    call_gemini,
    load_env_file,
    read_cache,
    retrieve_chunks,
    signature_key,
    verify_quote,
)


def write_valued_shapefile(input_shp: Path, output_shp: Path, df: pd.DataFrame, test_parcel_id: str | None = None) -> None:
    output_shp.parent.mkdir(parents=True, exist_ok=True)
    
    # Copy the projection file if it exists
    prj_in = input_shp.with_suffix(".prj")
    if prj_in.exists():
        output_shp.with_suffix(".prj").write_text(prj_in.read_text(encoding="utf-8"), encoding="utf-8")

    with shapefile.Reader(str(input_shp), encoding="utf-8") as r:
        with shapefile.Writer(str(output_shp), encoding="utf-8") as w:
            w.fields = r.fields[1:]  # Copy existing fields
            
            # Add new fields for valuation
            w.field("rag_match", "C", 10)
            w.field("rag_rate", "F", 15, 2)
            w.field("rag_val", "F", 18, 2)
            w.field("rag_chunk", "C", 50)
            
            df_dict = df.set_index("parcel_fid").to_dict("index")
            
            for i, shaperec in enumerate(r.iterShapeRecords()):
                if test_parcel_id and i not in df_dict:
                    continue  # Skip unvalued parcels when testing a specific one
                
                result = df_dict.get(i, {})
                
                new_rec = list(shaperec.record)
                new_rec.append(str(result.get("rag_matched", "false")))
                
                rate = result.get("rag_rate_per_aana")
                new_rec.append(float(rate) if rate and not pd.isna(rate) else 0.0)
                
                val = result.get("rag_total_minimum_value")
                new_rec.append(float(val) if val and not pd.isna(val) else 0.0)
                
                chunk = result.get("rag_source_chunk_id", "")
                new_rec.append(str(chunk)[:50])
                
                w.record(*new_rec)
                w.shape(shaperec.shape)


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-End RAG Valuation from Shapefile")
    parser.add_argument("--data-dir", default="data/raw/gis")
    parser.add_argument("--parcels", default="parcels.shp")
    parser.add_argument("--roads", default="roads.shp")
    parser.add_argument("--admin", default="admin_boundaries_kathmandu.shp")
    parser.add_argument("--touch-tolerance-m", type=float, default=3.0)
    parser.add_argument("--nearest-review-m", type=float, default=30.0)
    parser.add_argument("--area-name-search-m", type=float, default=150.0)
    parser.add_argument("--limit", type=int, default=0)
    
    parser.add_argument("--output-shp", default="outputs/valued_parcels/valued_parcels.shp")
    parser.add_argument("--cache", default="outputs/cache/rag_gemini_cache.jsonl")
    parser.add_argument("--env", default=".env")
    parser.add_argument("--docs-dir", default="data/raw/valuation_docs")
    parser.add_argument("--docs-pattern", default="*.md")
    parser.add_argument("--skip-index-rebuild", action="store_true")
    parser.add_argument("--chroma-path", default="./chroma_db")
    parser.add_argument("--collection-name", default="valuation_docs_raw")
    parser.add_argument("--model", default="gemini-3.1-flash-lite")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--limit-groups", type=int, default=0)
    parser.add_argument("--max-retries", type=int, default=3)
    parser.add_argument("--parcel-id", type=str, default=None, help="Process only this parcel ID (for testing)")
    args = parser.parse_args()

    load_env_file(Path(args.env))

    # 1. Chunk and Index Markdown
    embedder = JinaEmbedder()
    if not args.skip_index_rebuild:
        print(f"Chunking markdown documents from {args.docs_dir}...")
        chunks = chunk_all(args.docs_dir, args.docs_pattern)
        print(f"Indexing {len(chunks)} chunks...")
        index_chunks(chunks, embedder, chroma_path=args.chroma_path, collection_name=args.collection_name)

    # 2. Extract Facts from Shapefiles in-memory
    print("Extracting parcel facts from shapefiles...")
    facts_df = extract(args)

    # 3. Group facts to minimize LLM calls
    print("Grouping facts...")
    groups = build_group_table(facts_df)
    if args.limit_groups:
        groups = groups.head(args.limit_groups).copy()

    # 4. RAG matching per group
    cache_path = Path(args.cache)
    cache = read_cache(cache_path)
    
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        raise SystemExit("Missing Gemini API key in .env")
    
    from google import genai
    client = genai.Client()

    group_results: dict[str, dict[str, Any]] = {}

    for _, group in tqdm(groups.iterrows(), total=len(groups), desc="RAG Match"):
        key = str(group["_signature_key"])
        
        def run_pass(query_text: str, pass_name: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            chunks = retrieve_chunks(query_text, embedder, chroma_path=args.chroma_path, collection_name=args.collection_name, top_k=args.top_k)
            chunk_ids = "|".join([c["chunk_id"] for c in chunks])
            cache_key = hashlib.sha256(f"{args.model}|{key}|{pass_name}|{chunk_ids}".encode("utf-8")).hexdigest()
            
            if cache_key in cache:
                return cache[cache_key], chunks
                
            if not chunks:
                resp = {"matched": False, "reason": "no_chunks_retrieved"}
            else:
                selection = call_gemini(client, args.model, group, chunks, args.max_retries)
                if not selection.get("matched"):
                    resp = {"matched": False, "reason": selection.get("reason", "no_match")}
                else:
                    ok, verify_reason = verify_quote(selection, chunks)
                    if not ok:
                        resp = {"matched": False, "reason": f"rejected_unverifiable_llm_output:{verify_reason}"}
                    else:
                        resp = selection
            append_cache(cache_path, cache_key, resp)
            cache[cache_key] = resp
            return resp, chunks

        # Step 1: Primary Query (Municipality + Ward)
        primary_query = build_primary_query(group)
        response, chunks = run_pass(primary_query, "primary")
        
        # Step 2: Fallback Query (Nearest Chowk + Road Info)
        if not response.get("matched"):
            fallback_query = build_fallback_query(group)
            if fallback_query.strip():
                fallback_response, fallback_chunks = run_pass(fallback_query, "fallback")
                if fallback_response.get("matched"):
                    response = fallback_response
                    chunks = fallback_chunks
                else:
                    response["reason"] = f"primary_failed: {response.get('reason')}; fallback_failed: {fallback_response.get('reason')}"
                    # Merge chunks for reporting
                    chunks.extend(fallback_chunks)

        group_results[key] = {
            "llm_response": response,
            "retrieved_chunks": chunks
        }

    # 5. Apply results back to DataFrame
    print("Applying RAG results back to parcels...")
    facts_df["_signature_key"] = facts_df.apply(signature_key, axis=1)
    
    output_rows = []
    json_reports = []
    for _, fact in facts_df.iterrows():
        res_wrapper = group_results.get(str(fact["_signature_key"]))
        row = fact.to_dict()
        if res_wrapper is None:
            result = {"matched": False}
            chunks = []
        else:
            result = res_wrapper.get("llm_response", {"matched": False})
            chunks = res_wrapper.get("retrieved_chunks", [])
        
        rate = result.get("rate_per_aana")
        area = row.get("area_aana")
        total = ""
        try:
            if rate is not None and not pd.isna(rate):
                total = round(float(rate) * float(area), 2)
        except (TypeError, ValueError):
            total = ""
            
        row.update({
            "rag_matched": str(bool(result.get("matched"))).lower(),
            "rag_rate_per_aana": rate if rate is not None else "",
            "rag_total_minimum_value": total,
            "rag_source_chunk_id": result.get("source_chunk_id", ""),
        })
        output_rows.append(row)
        
        # Build JSON report
        used_text = next((c.get("full_text") for c in chunks if c.get("chunk_id") == result.get("source_chunk_id")), None)
        json_reports.append({
            "parcel_fid": row.get("parcel_fid"),
            "parcel_id": row.get("parcel_id") or row.get("fid"),
            "valuation_result": result,
            "text_used": used_text,
            "all_retrieved_texts": [c.get("full_text") for c in chunks]
        })
        
    final_df = pd.DataFrame(output_rows)

    # 6. Write to Shapefile
    input_shp = Path(args.data_dir) / args.parcels
    output_shp = Path(args.output_shp)
    if args.parcel_id:
        output_shp = output_shp.parent / f"test_{args.parcel_id}_{output_shp.name}"
    print(f"Writing valued shapefile to {output_shp}...")
    write_valued_shapefile(input_shp, output_shp, final_df, test_parcel_id=args.parcel_id)
    
    import json
    json_path = output_shp.with_suffix(".json")
    print(f"Writing valuation JSON report to {json_path}...")
    json_path.write_text(json.dumps(json_reports, indent=2, ensure_ascii=False), encoding="utf-8")
    
    print("Done!")


if __name__ == "__main__":
    main()
