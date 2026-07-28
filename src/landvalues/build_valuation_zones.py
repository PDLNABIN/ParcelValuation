import os
import json
import glob
import argparse
import requests
import sys
import time
import re
from pathlib import Path
from tqdm import tqdm
import geopandas as gpd
from shapely.geometry import LineString, Point, Polygon, MultiPoint
from landvalues.valuation_prompts import build_extraction_prompt, office_slug_for_source

def get_gemini_client():
    from google import genai
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("Missing API key")
    return genai.Client(api_key=api_key)

def get_openai_client():
    from openai import OpenAI
    api_key = os.environ.get("NVIDIA_API_KEY")
    if not api_key:
        raise ValueError("Missing NVIDIA API key")
    return OpenAI(
        base_url="https://integrate.api.nvidia.com/v1",
        api_key=api_key
    )

def _get_prompt(text: str, source_doc: str | None = None) -> str:
    return build_extraction_prompt(text, source_doc)

def parse_markdown_to_rules(gemini_client, text: str, source_doc: str | None = None) -> list[dict]:
    prompt = _get_prompt(text, source_doc)
    from google.genai import types
    
    import time
    config = types.GenerateContentConfig(
        temperature=0, 
        response_mime_type="application/json"
    )
    
    for attempt in range(5):
        try:
            response = gemini_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
                config=config
            )
            txt = response.text.strip()
            import re
            match = re.search(r'\{.*\}|\[.*\]', txt, re.DOTALL)
            if match:
                txt = match.group(0)
                
            data = json.loads(txt)
            
            if isinstance(data, dict):
                records = data.get("records", [])
                return records
            elif isinstance(data, list):
                return data
            else:
                return [data]
                
        except Exception as e:
            err_str = str(e)
            if "503" in err_str or "429" in err_str:
                print(f"API busy ({err_str[:40]}), retrying {attempt+1}/5...")
                time.sleep(10 * (attempt + 1))
            elif isinstance(e, json.JSONDecodeError):
                print(f"JSON parse error ({e}), retrying {attempt+1}/5...")
                time.sleep(2)
            else:
                print(f"Failed to parse JSON from Gemini: {e}")
                time.sleep(5)
                
    return []

def parse_markdown_to_rules_nim(text: str, source_doc: str | None = None) -> list[dict]:
    prompt = _get_prompt(text, source_doc)
    
    import requests
    invoke_url = "https://integrate.api.nvidia.com/v1/chat/completions"
    
    # User provided key for Gemma 4
    api_key = os.environ.get("NVIDIA_API_KEY")
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }

    payload = {
      "model": "google/gemma-4-31b-it",
      "messages": [
        {
          "role": "user",
          "content": prompt
        }
      ],
      "temperature": 1,
      "top_p": 0.95,
      "max_tokens": 16384,
      "stream": False
    }

    try:
        response = requests.post(invoke_url, headers=headers, json=payload, stream=False)
        response_json = response.json()
        
        if "choices" not in response_json or not response_json["choices"]:
            print(f"NIM Error Response: {response_json}")
            return []
            
        txt = response_json["choices"][0]["message"].get("content", "").strip()
        
        import re
        match = re.search(r'\{.*\}', txt, re.DOTALL)
        if match:
            txt = match.group(0)
            
        data = json.loads(txt)
        records = data.get("records", [])
            
        return records
    except Exception as e:
        print(f"Failed to parse JSON from NIM (gemma): {e}")
        return []



def chunk_markdown_document(text: str, source_doc: str = "") -> list[str]:
    lines = text.split('\n')
    header_lines = []
    for line in lines:
        if line.startswith('|') and len(line.strip()) > 3:
            break
        header_lines.append(line)
    header = "\n".join(header_lines).strip()
    
    table_lines = lines[len(header_lines):]
    if not table_lines:
        return [text]

    chunks = []
    current_chunk = []
    
    # Document-specific boundary detectors
    def is_boundary(line: str, prev_lines: list[str]) -> bool:
        if "Dillibazar" in source_doc:
            import re
            # 1. Non-table boundaries: Match **९२, **९७**, **१०४ etc.
            if bool(re.match(r'^\*\*[१२३४५६७८९०]+', line)):
                return True
                
            # 2. Table boundaries: New chunk starts on a row if the previous row was a fallback row
            if line.startswith('|'):
                # Look back up to 5 lines for the previous table row
                for p_line in reversed(prev_lines[-5:]):
                    if p_line.startswith('|'):
                        if "सम्मका सहायक बाटोमा" in p_line or "आयोजना सम्पन्न नभएको" in p_line or "एकीकरणमा परेका" in p_line or "वर्ग खुलेका नगर क्षेत्रभित्रका" in p_line:
                            return True
                        break
            return False
            
        elif "Chabahil" in source_doc:
            # Match serial number rows like "| १ |" or "| ६,७,८ |"
            # Or match bold VDC sub-headers like "| | **साविक जोरपाटी..."
            import re
            return bool(re.match(r'^\|\s*[१२३४५६७८९०,]+\s*\|', line)) or \
                   bool(re.match(r'^\|\s*\|\s*\*\*(?:साविक|मूलपानी)', line))
            
        elif "Kalanki" in source_doc:
            return line.startswith('###')
            
        elif "Sankhu" in source_doc:
            import re
            return bool(re.match(r'^\|\s*\*\*[१२३४५६७८९०]+\*\*\s*\|', line))
            
        elif "Manmaiju" in source_doc or "Tokha" in source_doc or "tokha" in source_doc:
            import re
            return line.startswith('###') or line.startswith('####') or bool(re.match(r'^[१२३४५६७८९०]+\.\s+साविक', line))
            
        else:
            # Fallback: Sliding window behavior, just split every 200 lines blindly if no matching rule
            return len(current_chunk) >= 200

    for line in table_lines:
        if current_chunk and is_boundary(line, current_chunk):
            chunks.append(header + "\n\n" + "\n".join(current_chunk))
            current_chunk = []
        current_chunk.append(line)

    if current_chunk:
        chunks.append(header + "\n\n" + "\n".join(current_chunk))
        
    # Fallback if chunks are empty for some reason
    if not chunks:
        chunks = [text]
        
    return chunks


def filter_markdown_to_area(text: str, area_filter: str | None) -> str:
    if not area_filter:
        return text

    lines = text.splitlines()
    filter_lower = area_filter.lower()
    match_idx = None
    match_level = None

    heading_pattern = re.compile(r"^(#{1,6})\s+(.+)$")
    for idx, line in enumerate(lines):
        heading_match = heading_pattern.match(line.strip())
        if not heading_match:
            continue
        if filter_lower in heading_match.group(2).lower():
            match_idx = idx
            match_level = len(heading_match.group(1))
            break

    if match_idx is None:
        print(f"Area filter '{area_filter}' did not match a Markdown heading; using full document.")
        return text

    end_idx = len(lines)
    for idx in range(match_idx + 1, len(lines)):
        heading_match = heading_pattern.match(lines[idx].strip())
        if heading_match and len(heading_match.group(1)) <= match_level:
            end_idx = idx
            break

    header_context = []
    for line in lines[:match_idx]:
        stripped = line.strip()
        if stripped.startswith("#") or "निर्णय नं" in stripped:
            header_context.append(line)

    return "\n".join(header_context + [""] + lines[match_idx:end_idx])

NEPALI_DIGIT_TRANS = str.maketrans("०१२३४५६७८९", "0123456789")

SURFACE_KEYS = ["main_road", "pitch_road", "auxiliary_pitch", "kachchi_gravel", "goreto_road", "no_road"]
WIDTH_KEYS = ["above_8m", "6_to_8m", "4_to_6m", "below_4m"]
CLASS_KEYS = ["class_ka", "class_kha", "class_ga", "class_gha", "class_nga", "class_cha"]


def _to_rate_number(value) -> int | float:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        return value
    text = str(value).translate(NEPALI_DIGIT_TRANS)
    digits = "".join(ch for ch in text if ch.isdigit())
    return int(digits) if digits else 0


def _decision_id(value) -> str:
    text = str(value or "").translate(NEPALI_DIGIT_TRANS)
    digits = "".join(ch for ch in text if ch.isdigit())
    return digits[:3] if digits else "1"


def _normalize_wards(value) -> list[int]:
    if not isinstance(value, list):
        return []
    wards = []
    for item in value:
        digits = "".join(ch for ch in str(item).translate(NEPALI_DIGIT_TRANS) if ch.isdigit())
        if digits:
            wards.append(int(digits))
    return wards


def _normalize_rate_block(block, keys: list[str]) -> dict:
    if not isinstance(block, dict):
        block = {}
    return {key: _to_rate_number(block.get(key, 0)) for key in keys}


def _record_fingerprint(record: dict) -> str:
    tracking = record.get("tracking", {}) if isinstance(record.get("tracking"), dict) else {}
    location = record.get("location", {}) if isinstance(record.get("location"), dict) else {}
    valuation = record.get("valuation", {}) if isinstance(record.get("valuation"), dict) else {}
    return json.dumps(
        {
            "raw_description": tracking.get("raw_description", ""),
            "route_description_np": location.get("route_description_np", ""),
            "valuation": valuation,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def normalize_records(records: list[dict], source_doc: str) -> list[dict]:
    normalized = []
    seen = set()
    office_slug = office_slug_for_source(source_doc)

    for record in records:
        if not isinstance(record, dict):
            continue
        fingerprint = _record_fingerprint(record)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)

        tracking = record.get("tracking", {})
        if not isinstance(tracking, dict):
            tracking = {}
        location = record.get("location", {})
        if not isinstance(location, dict):
            location = {}
        bounds = location.get("administrative_bounds", {})
        if not isinstance(bounds, dict):
            bounds = {}
        valuation = record.get("valuation", {})
        if not isinstance(valuation, dict):
            valuation = {}

        tracking = {
            "sn_or_nirnaya_number": str(tracking.get("sn_or_nirnaya_number", "")),
            "raw_description": str(tracking.get("raw_description", "")),
        }
        location = {
            "geographic_type": location.get("geographic_type") if location.get("geographic_type") in {"route", "area", "landmark", "ward"} else "route",
            "route_description_np": str(location.get("route_description_np", "")),
            "administrative_bounds": {
                "current_municipality": str(bounds.get("current_municipality", "")),
                "current_wards": _normalize_wards(bounds.get("current_wards", [])),
            },
        }
        valuation = {
            "unit": str(valuation.get("unit", "")),
            "is_default_rate": bool(valuation.get("is_default_rate", False)),
            "rates_by_surface": _normalize_rate_block(valuation.get("rates_by_surface", {}), SURFACE_KEYS),
            "rates_by_width": _normalize_rate_block(valuation.get("rates_by_width", {}), WIDTH_KEYS),
            "rates_by_area_class": _normalize_rate_block(valuation.get("rates_by_area_class", {}), CLASS_KEYS),
        }

        decision = _decision_id(tracking["sn_or_nirnaya_number"])
        normalized.append(
            {
                "record_id": f"{office_slug}-{decision}-{len(normalized) + 1:03d}",
                "tracking": tracking,
                "location": location,
                "valuation": valuation,
                "source_doc": Path(source_doc).name,
            }
        )

    return normalized

LANDMARKS_CACHE_FILE = Path("outputs/valuation_rules/landmarks_cache.json")
LANDMARKS_CACHE = {}
if LANDMARKS_CACHE_FILE.exists():
    try:
        with open(LANDMARKS_CACHE_FILE, "r", encoding="utf-8") as f:
            LANDMARKS_CACHE.update(json.load(f))
    except Exception as e:
        print(f"Warning: Failed to load landmarks cache: {e}")

def extract_landmarks(client, description: str, rule_type: str) -> list[dict]:
    if not description.strip():
        return []
        
    cache_key = f"{rule_type}::{description}"
    if cache_key in LANDMARKS_CACHE:
        return LANDMARKS_CACHE[cache_key]
        
    prompt = f"""
    Interpret this Nepali land valuation geographic description using Google Maps.
    The rule type is: {rule_type}

    Description:
    {description}

    Return ONLY valid JSON.
    {{
      "landmarks": [
        {{
          "name": "name of place",
          "latitude": 27.xxxx,
          "longitude": 85.xxxx
        }}
      ]
    }}
    """
    from google.genai import types
    config = types.GenerateContentConfig(
        tools=[types.Tool(google_maps=types.GoogleMaps())],
        temperature=0
    )
    try:
        response = client.models.generate_content(
            model="gemini-3.1-flash-lite",
            contents=prompt,
            config=config
        )
        txt = response.text.strip()
        if txt.startswith("```"):
            txt = txt.split("\n", 1)[1]
            txt = txt.rsplit("```", 1)[0].strip()
        data = json.loads(txt)
        res = data.get("landmarks", [])
        
        # Save to cache
        LANDMARKS_CACHE[cache_key] = res
        with open(LANDMARKS_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(LANDMARKS_CACHE, f, ensure_ascii=False, indent=2)
            
        return res
    except Exception as e:
        print(f"Failed to extract landmarks: {e}")
        return []

def get_osrm_route(coords: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(coords) < 2:
        return coords
        
    route = []
    for i in range(len(coords) - 1):
        lon1, lat1 = coords[i]
        lon2, lat2 = coords[i + 1]
        url = f"https://router.project-osrm.org/route/v1/foot/{lon1},{lat1};{lon2},{lat2}?overview=full&geometries=geojson"
        try:
            r = requests.get(url).json()
            if r.get("code") == "Ok":
                segment = [(lon, lat) for lon, lat in r["routes"][0]["geometry"]["coordinates"]]
                if route:
                    segment = segment[1:]
                route.extend(segment)
            else:
                route.extend([(lon1, lat1), (lon2, lat2)]) # straight line fallback
        except:
            route.extend([(lon1, lat1), (lon2, lat2)])
    return route

def process_documents(
    docs_dir: str,
    out_shp: str,
    parser_type: str,
    refresh_cache: bool = False,
    parse_only: bool = False,
    source_filter: str | None = None,
    area_filter: str | None = None,
    disable_chunking: bool = False,
):
    gemini_client = None
    md_files = glob.glob(os.path.join(docs_dir, "*.md"))
    if source_filter:
        source_filter_lower = source_filter.lower()
        md_files = [file for file in md_files if source_filter_lower in os.path.basename(file).lower()]
        if not md_files:
            raise ValueError(f"No Markdown valuation documents matched --source-filter '{source_filter}'")
    
    cache_file = Path("outputs/valuation_rules/parsed_rules.json")
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    
    all_rules = []
    
    if cache_file.exists() and not refresh_cache:
        print(f"Loading parsed rules from cache: {cache_file}...")
        with open(cache_file, "r", encoding="utf-8") as f:
            all_rules = json.load(f)
    else:
        if parser_type == "gemini":
            gemini_client = get_gemini_client()
        # 1. Parse all tables
        print(f"Parsing Markdown documents with {parser_type.upper()}...")
        for file in md_files:
                
            print(f"Parsing {file}...")
            with open(file, "r", encoding="utf-8") as f:
                text = f.read()
            
            source_doc = os.path.basename(file)
            text = filter_markdown_to_area(text, area_filter)
            file_rules = []
            if disable_chunking:
                chunks = [text]
            else:
                chunks = chunk_markdown_document(text, source_doc)
            
            import concurrent.futures
            
            def process_chunk(args):
                i, chunk = args
                print(f"  -> Processing chunk {i+1}/{len(chunks)}")
                if parser_type == "gemini":
                    # Free tier Gemini has strict RPM limits, so we still sleep slightly but let the backoff handle 429s
                    time.sleep(2) 
                    return parse_markdown_to_rules(gemini_client, chunk, source_doc)
                else:
                    return parse_markdown_to_rules_nim(chunk, source_doc)

            # Use ThreadPoolExecutor to run chunks in parallel
            max_workers = 3 if parser_type == "gemini" else 5
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                results = list(executor.map(process_chunk, enumerate(chunks)))
                
            for rules in results:
                file_rules.extend(rules)

            normalized_file_rules = normalize_records(file_rules, source_doc)
            print(f"  -> Extracted {len(normalized_file_rules)} normalized records from {source_doc}")
            all_rules.extend(normalized_file_rules)
            
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(all_rules, f, ensure_ascii=False, indent=2)
        print(f"Saved {len(all_rules)} parsed rules to {cache_file}")

    if parse_only:
        print(f"Parse-only complete: {len(all_rules)} rules available in {cache_file}")
        return
        
    # 2. Extract Geometries
    gemini_client = gemini_client or get_gemini_client()
    print("Extracting Geometries with Google Maps + OSRM...")
    spatial_rules = []
    default_rules = []
    
    for rule in tqdm(all_rules):
        loc = rule.get("location", {})
        val = rule.get("valuation", {})
        geo_type = loc.get("geographic_type", "route")
        
        if val.get("is_default_rate") or geo_type == "ward":
            default_rules.append(rule)
            continue
            
        route_info = loc.get("route_description_np", "")
        if not route_info:
            continue
            
        # Add rate limit sleep for Gemini free tier geocoding (15 RPM)
        time.sleep(4.2)
            
        landmarks = extract_landmarks(gemini_client, route_info, geo_type)
        if not landmarks:
            continue
            
        # OSRM expects (lon, lat)
        coords = [(lm["longitude"], lm["latitude"]) for lm in landmarks if "longitude" in lm and "latitude" in lm]
        if not coords:
            continue
            
        geom = None
        if geo_type == "route":
            route_coords = get_osrm_route(coords)
            if len(route_coords) > 1:
                geom = LineString(route_coords)
            elif len(route_coords) == 1:
                geom = Point(route_coords[0])
        else: # area or landmark
            if len(coords) == 1:
                geom = Point(coords[0])
            elif len(coords) == 2:
                geom = LineString(coords)
            else:
                geom = MultiPoint(coords).convex_hull
                
        if geom and not geom.is_empty:
            rule["geometry"] = geom
            spatial_rules.append(rule)
            
    # 3. Load Admin Boundaries for Default Rules
    admin_gdf = None
    admin_path = Path("data/raw/gis/Kathmandu.shp")
    if admin_path.exists():
        admin_gdf = gpd.read_file(admin_path, engine="pyogrio")
        admin_gdf = admin_gdf.to_crs(epsg=4326)
    
    # 4. Build Valuation Zones
    # We will build layers and assign priorities. 
    # Priority 1: Routes
    # Priority 2: Areas
    # Priority 3: Defaults (Ward polygons)
    
    for rule in default_rules:
        if admin_gdf is not None:
            loc = rule.get("location", {}).get("administrative_bounds", {})
            mun_name = loc.get("current_municipality", "").lower()
            wards = loc.get("current_wards", [])
            
            # Filter admin_gdf
            mask = admin_gdf.geometry.is_valid
            
            # Since user provides Nepali strings for current_municipality, matching against English admin_gdf is tricky.
            # We will rely primarily on Ward_No matching if provided. If we have to match municipality, 
            # we check if the first few English letters match if the AI happens to output English, 
            if wards:
                ward_strs = [str(w) for w in wards]
                mask = mask & admin_gdf["Ward_No"].astype(str).isin(ward_strs)
                
            if mun_name:
                mun_mask = admin_gdf["Mun_Name"].str.lower().str.contains(mun_name, na=False)
                if mun_mask.any():
                    mask = mask & mun_mask
                
            matched_polys = admin_gdf[mask]
            if not matched_polys.empty:
                # Union the matching polygons
                rule["geometry"] = matched_polys.union_all()
                spatial_rules.append(rule)
        
    out_shp_path = Path(out_shp)
    out_shp_path.parent.mkdir(parents=True, exist_ok=True)
    
    if not spatial_rules:
        print(f"Writing 0 spatial rules to {out_shp_path}...")
        return
        
    print(f"Writing {len(spatial_rules)} spatial rules to {out_shp_path}...")
    
    rows = []
    for rule in spatial_rules:
        geom = rule.get("geometry")
        if geom is None or geom.is_empty:
            continue
            
        loc = rule.get("location", {})
        geo_type = loc.get("geographic_type", "route")
        
        priority = 3
        if geo_type == "route":
            priority = 1
        elif geo_type in ["area", "landmark"]:
            priority = 2
            
        track = rule.get("tracking", {})
        val = rule.get("valuation", {})
        surf = val.get("rates_by_surface", {})
        meta = rule.get("document_metadata", {})
        
        rows.append({
            "rule_id": str(rule.get("record_id", ""))[:50],
            "doc": str(rule.get("source_doc", ""))[:50],
            "f_year": str(meta.get("fiscal_year", "")),
            "office": str(meta.get("issuing_office", "")),
            "sn_num": str(track.get("sn_or_nirnaya_number", "")),
            "m_rate": float(surf.get("main_road") or 0.0),
            "p_rate": float(surf.get("pitch_road") or 0.0),
            "k_rate": float(surf.get("kachchi_gravel") or 0.0),
            "g_rate": float(surf.get("goreto_road") or 0.0),
            "no_rd": float(surf.get("no_road") or 0.0),
            "aux_p": float(surf.get("auxiliary_pitch") or 0.0),
            "desc": str(track.get("raw_description", "")),
            "reasoning": str(track.get("reasoning", "")),
            "priority": int(priority),
            "geometry": geom
        })
        
    if rows:
        gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
        
        # QGIS struggles with mixed geometry types in a single GPKG layer.
        # We will split the GeoDataFrame by geometry type and write to separate layers.
        geom_types = gdf.geometry.type.unique()
        for gtype in geom_types:
            sub_gdf = gdf[gdf.geometry.type == gtype]
            layer_name = f"valuation_{gtype.lower()}s"
            sub_gdf.to_file(out_shp_path, driver="GPKG", layer=layer_name)
            
        print(f"Successfully generated {out_shp_path} with layers for {geom_types}")

if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv(".env", override=True)
    parser = argparse.ArgumentParser()
    parser.add_argument("--docs-dir", type=Path, default="data/raw/valuation_docs")
    parser.add_argument("--out-shp", type=Path, default="outputs/valuation_rules/valuation_zones.gpkg")
    parser.add_argument("--parser", type=str, choices=["gemini", "nim"], default="gemini", help="Which LLM to use for markdown parsing")
    parser.add_argument("--test", action="store_true", help="Run only on a single file for testing")
    parser.add_argument("--refresh-cache", action="store_true", help="Regenerate parsed valuation rules instead of loading the existing cache")
    parser.add_argument("--parse-only", action="store_true", help="Only generate/load parsed JSON rules; skip geometry extraction")
    parser.add_argument("--source-filter", type=str, default=None, help="Only parse Markdown files whose filename contains this text, e.g. Tokha or Manmaiju")
    parser.add_argument("--area-filter", type=str, default=None, help="Only parse the Markdown heading section whose heading contains this text")
    parser.add_argument("--disable-chunking", action="store_true", help="Pass the entire Markdown file to the LLM at once instead of semantic chunking")
    args = parser.parse_args()
    
    # Patch sys.argv for the process_documents check
    if args.test:
        import sys
        if "test" not in sys.argv:
            sys.argv.append("test")
            
    process_documents(
        args.docs_dir,
        args.out_shp,
        args.parser,
        refresh_cache=args.refresh_cache,
        parse_only=args.parse_only,
        source_filter=args.source_filter,
        area_filter=args.area_filter,
        disable_chunking=args.disable_chunking,
    )
