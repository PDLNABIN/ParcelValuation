from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import time
from pathlib import Path
from typing import Any

import pandas as pd
from tqdm import tqdm

from landvalues.chunking import chunk_all
from landvalues.embedding import JinaEmbedder, get_collection, index_chunks

NEPALI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

ROAD_TYPE_NEPALI = {
    "pitch": "पिच सडक",
    "kachchi": "कच्ची मोटरबाटो",
    "kachchi_or_service": "कच्ची मोटरबाटो",
    "goreto": "गोरेटो बाटो",
    "no_road": "बाटो नभएको",
    "pitch_unknown_surface": "पिच सडक",
}

SELECTION_SYSTEM_PROMPT = """You are reading raw excerpts from official Nepali land valuation \
notices (Markdown tables). Given a parcel's facts, find the single row that applies (matching \
municipality/area, ward, and road type/width) and report its minimum valuation rate per aana. \
You must quote the exact table row (verbatim, unmodified) that contains the rate you are reporting \
in `source_quote`. If no excerpt clearly applies, set matched to false. Do not compute or guess a \
rate that is not explicitly written in the provided text."""


def build_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "matched": {"type": "boolean"},
            "rate_per_aana": {"type": "number"},
            "source_chunk_id": {"type": "string"},
            "source_quote": {"type": "string"},
            "confidence": {"type": "number"},
            "needs_review": {"type": "boolean"},
            "reason": {"type": "string"},
        },
        "required": ["matched", "rate_per_aana", "source_chunk_id", "source_quote", "confidence", "needs_review", "reason"],
    }


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def read_cache(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    cache: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            item = json.loads(line)
            cache[item["cache_key"]] = item["response"]
    return cache


def append_cache(path: Path, cache_key: str, response: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"cache_key": cache_key, "response": response}, ensure_ascii=False) + "\n")


MUNICIPALITY_NEPALI = {
    "kathmandu": "काठमाडौं",
    "kmc": "काठमाडौं",
    "lalitpur": "ललितपुर",
    "lmc": "ललितपुर",
    "bhaktapur": "भक्तपुर",
    "kirtipur": "कीर्तिपुर",
    "madhyapur thimi": "मध्यपुर थिमी",
    "tokha": "टोखा",
    "tarakeshwar": "तारकेश्वर",
    "nagarjun": "नगार्जुन",
    "chandragiri": "चन्द्रागिरी",
    "gokarneshwar": "गोकर्णेश्वर",
    "budhanilkantha": "बुढानिलकण्ठ",
    "kageshwari manohara": "कागेश्वरी मनोहरा",
    "shankharapur": "शंखरापुर",
    "dakshinkali": "दक्षिणकाली",
}

def translate_municipality(name: Any) -> str:
    if pd.isna(name):
        return ""
    name_lower = str(name).strip().lower()
    return MUNICIPALITY_NEPALI.get(name_lower, str(name))

def build_primary_query(fact: pd.Series | dict[str, Any]) -> str:
    mun = translate_municipality(fact.get("municipality", ""))
    ward = fact.get("ward", "")
    
    if pd.isna(ward):
        ward = ""
        
    # Example: "काठमाडौं वडा नं ५"
    if mun and ward:
        return f"{mun} वडा नं {ward}"
    if ward:
        return f"वडा नं {ward}"
    return mun

def build_fallback_query(fact: pd.Series | dict[str, Any]) -> str:
    road_type_np = ROAD_TYPE_NEPALI.get(str(fact.get("connected_road_type", "")), "")
    chowk = str(fact.get("nearest_chowk_area_name", "")).strip()
    if pd.isna(fact.get("nearest_chowk_area_name")):
        chowk = ""
    road_name = str(fact.get("connected_road_name", "")).strip()
    if pd.isna(fact.get("connected_road_name")):
        road_name = ""
        
    parts = []
    if chowk:
        parts.append(chowk)
    if road_name:
        parts.append(road_name)
    if road_type_np:
        parts.append(f"{road_type_np} बाटो")
        
    return " ".join(parts)


def retrieve_chunks(query_text: str, embedder: JinaEmbedder, chroma_path: str = "./chroma_db", collection_name: str = "valuation_docs_raw", top_k: int = 6) -> list[dict[str, Any]]:
    collection = get_collection(chroma_path, collection_name)
    if not query_text.strip():
        return []
    query_vec = embedder.embed_query(query_text)

    result = collection.query(
        query_embeddings=[query_vec],
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )

    if not result["ids"] or not result["ids"][0]:
        return []

    return [
        {"chunk_id": cid, "text": doc, "distance": dist, **meta}
        for cid, doc, meta, dist in zip(
            result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0]
        )
    ]


def signature_columns() -> list[str]:
    return [
        "municipality",
        "ward",
        "touches_road",
        "connected_road_name",
        "connected_road_highway",
        "connected_road_surface",
        "connected_road_type",
        "connected_road_width_m",
        "nearest_chowk_area_name",
        "parcel_class",
    ]


def normalize_signature_value(value: Any) -> str:
    if pd.isna(value):
        return ""
    value = str(value).strip()
    try:
        number = float(value)
        return str(round(number, 2))
    except ValueError:
        return value.lower()


def signature_key(fact: pd.Series) -> str:
    payload = {col: normalize_signature_value(fact.get(col, "")) for col in signature_columns()}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def compact_fact(fact: pd.Series | dict[str, Any]) -> dict[str, Any]:
    return {col: clean_json_value(fact.get(col, "")) for col in signature_columns() + ["area_aana", "data_quality_flags", "spatial_review_reason"] if col in fact}


def clean_json_value(value: Any) -> Any:
    if pd.isna(value):
        return ""
    if hasattr(value, "item"):
        return value.item()
    return value


def call_gemini(client: Any, model: str, fact: pd.Series | dict[str, Any], chunks: list[dict[str, Any]], max_retries: int) -> dict[str, Any]:
    prompt = json.dumps(
        {
            "parcel_facts": compact_fact(fact),
            "retrieved_excerpts": [{"chunk_id": c["chunk_id"], "text": c["text"]} for c in chunks],
        },
        ensure_ascii=False,
    )

    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config={
                    "system_instruction": SELECTION_SYSTEM_PROMPT,
                    "response_mime_type": "application/json",
                    "response_json_schema": build_schema(),
                    "thinking_config": {"thinking_level": "low"},
                },
            )
            return json.loads(response.text)
        except Exception as exc:
            if attempt == max_retries - 1:
                return {
                    "matched": False,
                    "rate_per_aana": None,
                    "source_chunk_id": None,
                    "source_quote": None,
                    "confidence": 0.0,
                    "needs_review": True,
                    "reason": f"gemini_error: {type(exc).__name__}: {exc}",
                }
            time.sleep((2**attempt) + random.random())
    raise RuntimeError("unreachable")


def verify_quote(selection: dict[str, Any], chunks: list[dict[str, Any]]) -> tuple[bool, str]:
    chunk = next((c for c in chunks if c["chunk_id"] == selection.get("source_chunk_id")), None)
    if chunk is None:
        return False, "source_chunk_id_not_in_retrieved_set"
    quote = (selection.get("source_quote") or "").strip()
    if not quote or quote not in chunk["text"]:
        return False, "quote_not_found_verbatim_in_chunk"

    digits = re.sub(r"[^0-9०-९]", "", quote.translate(NEPALI_DIGITS))
    if not digits:
        return False, "no_numeric_rate_found_in_quoted_text"
    return True, ""


def build_group_table(facts: pd.DataFrame) -> pd.DataFrame:
    facts = facts.copy()
    facts["_signature_key"] = facts.apply(signature_key, axis=1)
    grouped = (
        facts.groupby("_signature_key", dropna=False)
        .agg({**{col: "first" for col in signature_columns()}, "parcel_id": "count"})
        .rename(columns={"parcel_id": "parcel_count"})
        .reset_index()
    )
    return grouped


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG + Gemini matcher for parcel land valuation (Raw Markdown approach).")
    parser.add_argument("--facts", default="outputs/facts/parcel_facts.csv")
    parser.add_argument("--output", default="outputs/values/rag/parcel_values_rag.csv")
    parser.add_argument("--xlsx", default="outputs/values/rag/parcel_values_rag.xlsx")
    parser.add_argument("--cache", default="outputs/cache/rag_gemini_cache.jsonl")
    parser.add_argument("--env", default=".env", help="Optional .env file containing GEMINI_API_KEY or GOOGLE_API_KEY.")
    parser.add_argument("--docs-dir", default="data/raw/valuation_docs", help="Official Nepali valuation Markdown documents used to build the Chroma DB.")
    parser.add_argument("--docs-pattern", default="*.md")
    parser.add_argument("--skip-index-rebuild", action="store_true", help="Use the existing Chroma index instead of rebuilding it.")
    parser.add_argument("--chroma-path", default="./chroma_db")
    parser.add_argument("--collection-name", default="valuation_docs_raw")
    parser.add_argument("--model", default="gemini-3.1-flash-lite")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--limit-groups", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true", help="Only retrieve candidates; do not call Gemini.")
    parser.add_argument("--max-retries", type=int, default=3)
    args = parser.parse_args()

    load_env_file(Path(args.env))

    embedder = JinaEmbedder()

    if not args.skip_index_rebuild:
        print(f"Chunking markdown documents from {args.docs_dir}...")
        chunks = chunk_all(args.docs_dir, args.docs_pattern)
        print(f"Indexing {len(chunks)} chunks...")
        index_chunks(chunks, embedder, chroma_path=args.chroma_path, collection_name=args.collection_name)

    facts = pd.read_csv(args.facts)
    groups = build_group_table(facts)
    if args.limit_groups:
        groups = groups.head(args.limit_groups).copy()

    cache_path = Path(args.cache)
    cache = read_cache(cache_path)
    client = None
    if not args.dry_run:
        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            raise SystemExit(
                "Missing Gemini API key. Set one first, for example: "
                "$env:GEMINI_API_KEY='YOUR_KEY'; then rerun this command."
            )
        from google import genai
        client = genai.Client()

    group_results: dict[str, dict[str, Any]] = {}

    for _, group in tqdm(groups.iterrows(), total=len(groups), desc="RAG groups"):
        key = str(group["_signature_key"])
        primary_query = build_primary_query(group)
        chunks = retrieve_chunks(primary_query, embedder, chroma_path=args.chroma_path, collection_name=args.collection_name, top_k=args.top_k)
        chunk_ids = "|".join([c["chunk_id"] for c in chunks])
        cache_key = hashlib.sha256(f"{args.model}|{key}|{chunk_ids}".encode("utf-8")).hexdigest()

        if args.dry_run:
            group_results[key] = {
                "matched": False,
                "reason": "dry_run_no_llm_call",
            }
            continue

        if cache_key in cache:
            response = cache[cache_key]
        else:
            if not chunks:
                response = {"matched": False, "reason": "no_chunks_retrieved"}
            else:
                selection = call_gemini(client, args.model, group, chunks, args.max_retries)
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
            
            append_cache(cache_path, cache_key, response)
        group_results[key] = response

    facts["_signature_key"] = facts.apply(signature_key, axis=1)
    output_rows: list[dict[str, Any]] = []
    for _, fact in facts.iterrows():
        result = group_results.get(str(fact["_signature_key"]))
        row = fact.drop(labels=["_signature_key"]).to_dict()
        if result is None:
            result = {
                "matched": False,
                "reason": "group_not_processed_limit_groups",
            }
        
        rate = result.get("rate_per_aana")
        area = row.get("area_aana")
        total = ""
        try:
            if rate is not None and not pd.isna(rate):
                total = round(float(rate) * float(area), 2)
        except (TypeError, ValueError):
            total = ""
            
        row.update(
            {
                "rag_matched": str(bool(result.get("matched"))).lower(),
                "rag_rate_per_aana": rate if rate is not None else "",
                "rag_total_minimum_value": total,
                "rag_source_chunk_id": result.get("source_chunk_id", ""),
                "rag_source_quote": result.get("source_quote", ""),
                "rag_confidence": result.get("confidence", 0.0),
                "rag_needs_review": str(bool(result.get("needs_review", True))).lower(),
                "rag_reason": result.get("reason", ""),
            }
        )
        output_rows.append(row)

    output_df = pd.DataFrame(output_rows)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output_df.to_csv(output, index=False, encoding="utf-8-sig")
    if args.xlsx:
        output_df.to_excel(args.xlsx, index=False)

    print(f"Wrote {len(output_df):,} parcel rows to {output}")


if __name__ == "__main__":
    main()
