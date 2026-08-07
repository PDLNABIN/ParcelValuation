import argparse
import sys
import os
import json
import time
from pathlib import Path
from dotenv import load_dotenv
from rich.console import Console

console = Console()

def process_markdown(md_path: Path, gemini_key: str):
    from google import genai
    from google.genai import types
    from landvalues.valuation_prompts import build_extraction_prompt
    import tenacity
    import json_repair
    
    client = genai.Client(
        api_key=gemini_key,
        http_options={'timeout': 600_000}
    )
    
    with open(md_path, 'r', encoding='utf-8') as f:
        md_text = f.read()
        
    console.print(f"[bold cyan]Processing entire document ({len(md_text)} chars) with Gemini 3.5 Flash Lite...[/bold cyan]")
    
    @tenacity.retry(
        stop=tenacity.stop_after_attempt(15),
        wait=tenacity.wait_exponential(multiplier=2, min=5, max=60),
        retry=tenacity.retry_if_exception_type(Exception),
        before_sleep=lambda rs: console.print(f"[yellow]Retry {rs.attempt_number}/15 for generation, waiting...[/yellow]"),
        reraise=True
    )
    def robust_generate(prompt):
        return client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                max_output_tokens=65536
            )
        )
        
    prompt = build_extraction_prompt(md_text, md_path)
    
    with console.status(f"[bold magenta]Gemini is thinking...[/bold magenta]"):
        response = robust_generate(prompt)
            
    if not response.text:
        console.print("[bold red]Received empty response.[/bold red]")
        sys.exit(1)
        
    try:
        data = json_repair.repair_json(response.text, return_objects=True)
        if isinstance(data, dict) and "records" in data:
            records = data["records"]
        elif isinstance(data, list):
            records = data
        else:
            records = [data]
            
        console.print(f"[bold green]Successfully extracted {len(records)} valuation rules![/bold green]")
        return records
    except Exception as e:
        console.print(f"[bold red]Failed to parse output.[/bold red]")
        print(response.text[:1000] + "\n...[truncated]")
        sys.exit(1)


def start_chandra_server(chandra_key: str):
    import requests
    import time
    if not chandra_key: return
    console.print(f"[bold cyan]Starting LLaMA server on Chandra OCR...[/bold cyan]")
    headers = {"X-API-Key": chandra_key}
    try:
        start_resp = requests.post("https://chandra-ocr.naxadev.com/start-server", headers=headers)
        if start_resp.status_code == 200:
            console.print(f"[bold yellow]Server started. Waiting 10 seconds for it to initialize...[/bold yellow]")
            time.sleep(10)
        else:
            console.print(f"[bold red]Failed to start server: {start_resp.text}[/bold red]")
    except Exception as e:
        console.print(f"[bold red]Error starting server: {e}[/bold red]")

def stop_chandra_server(chandra_key: str):
    import requests
    if not chandra_key: return
    console.print(f"[bold cyan]Stopping Chandra OCR server...[/bold cyan]")
    headers = {"X-API-Key": chandra_key}
    try:
        stop_resp = requests.post("https://chandra-ocr.naxadev.com/stop-server", headers=headers)
        if stop_resp.status_code == 200:
            console.print(f"[bold green]Server stopped successfully.[/bold green]")
        else:
            console.print(f"[bold yellow]Warning: Failed to stop server: {stop_resp.text}[/bold yellow]")
    except Exception as e:
        console.print(f"[bold yellow]Warning: Error stopping server: {e}[/bold yellow]")

def process_pdf(pdf_path: Path, gemini_key: str, chandra_key: str = None):
    import requests
    import time
    
    if not chandra_key:
        console.print("[bold red]Please provide --chandra-key to process PDF files via Chandra OCR, or provide a .md file directly.[/bold red]")
        sys.exit(1)
        
    headers = {"X-API-Key": chandra_key}
    console.print(f"[bold cyan]Sending {pdf_path.name} to Chandra OCR...[/bold cyan]")
    
    with open(pdf_path, 'rb') as f:
        resp = requests.post(
            "https://chandra-ocr.naxadev.com/process",
            headers=headers,
            files={"file": (pdf_path.name, f, "application/pdf")}
        )
        
    if resp.status_code not in (200, 202):
        console.print(f"[bold red]Chandra OCR failed with status {resp.status_code}: {resp.text}[/bold red]")
        sys.exit(1)
        
    task_data = resp.json()
    task_id = task_data.get("task_id")
    
    if not task_id:
        console.print(f"[bold red]Could not find task_id in response: {task_data}[/bold red]")
        sys.exit(1)
        
    console.print(f"[bold yellow]Started Chandra OCR task: {task_id}[/bold yellow]")
    
    while True:
        status_resp = requests.get(f"https://chandra-ocr.naxadev.com/status/{task_id}", headers=headers)
        if status_resp.status_code != 200:
            console.print(f"[bold red]Failed to get task status: {status_resp.text}[/bold red]")
            sys.exit(1)
            
        status_data = status_resp.json()
        state = status_data.get("status")
        console.print(f"Task status: {state}")
        
        if state == "completed":
            break
        elif state in ["failed", "deleted"]:
            console.print(f"[bold red]Chandra OCR task failed: {status_data}[/bold red]")
            sys.exit(1)
            
        time.sleep(5)
        
    console.print("[bold green]Chandra OCR complete! Downloading Markdown result...[/bold green]")
    result_resp = requests.get(f"https://chandra-ocr.naxadev.com/result/{task_id}", headers=headers)
    
    if result_resp.status_code != 200:
        console.print(f"[bold red]Failed to get markdown result: {result_resp.text}[/bold red]")
        sys.exit(1)
        
    # The result might be a JSON containing the markdown or raw text
    try:
        res_json = result_resp.json()
        md_text = res_json.get("markdown") or res_json.get("result") or result_resp.text
    except Exception:
        md_text = result_resp.text
        
    # Save the markdown file locally so we don't have to OCR it again
    md_path = pdf_path.with_suffix('.md')
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(md_text)
        
    console.print(f"[bold green]Saved markdown to {md_path}[/bold green]")
    
    
    # Now process the markdown using the existing markdown function
    return process_markdown(md_path, gemini_key)


def merge_sub_rules(records: list[dict]) -> list[dict]:
    # Pass 1: Merge explicit sub-rules via applies_to
    lookup = {}
    for r in records:
        rid = r.get("record_id")
        if rid:
            lookup[rid] = r

    pass1_records = []
    
    for r in records:
        track = r.get("tracking", {})
        applies_to = track.get("applies_to", [])
        
        if isinstance(applies_to, str):
            applies_to = [applies_to] if applies_to else []
            
        if applies_to:
            for base_id in applies_to:
                if base_id in lookup:
                    base_rule = lookup[base_id]
                    sub_surf = r.get("valuation", {}).get("rates_by_surface", {})
                    base_surf = base_rule.setdefault("valuation", {}).setdefault("rates_by_surface", {})
                    for k, v in sub_surf.items():
                        if v and float(v) > 0:
                            base_surf[k] = v
                            
                    sub_cls = r.get("valuation", {}).get("rates_by_area_class", {})
                    base_cls = base_rule.setdefault("valuation", {}).setdefault("rates_by_area_class", {})
                    for k, v in sub_cls.items():
                        if v and float(v) > 0:
                            base_cls[k] = v
                            
                    sub_wid = r.get("valuation", {}).get("rates_by_width", {})
                    base_wid = base_rule.setdefault("valuation", {}).setdefault("rates_by_width", {})
                    for k, v in sub_wid.items():
                        if v and float(v) > 0:
                            base_wid[k] = v
                            
                    sub_desc = track.get("raw_description", "")
                    if sub_desc:
                        base_desc = base_rule.get("tracking", {}).get("raw_description", "")
                        base_rule["tracking"]["raw_description"] = f"{base_desc} | {sub_desc}"
        else:
            pass1_records.append(r)
            
    # Pass 2: Merge generic rules that share the exact same municipality and wards
    pass2_records = []
    generic_group = {}
    
    for r in pass1_records:
        loc = r.get("location", {})
        val = r.get("valuation", {})
        geo_type = loc.get("geographic_type", "")
        is_default = val.get("is_default_rate", False)
        
        # Group generic rules by ward OR area name
        if geo_type in ["ward", "area"] or is_default:
            mun = str(loc.get("administrative_bounds", {}).get("current_municipality", "")).strip().lower()
            wards = loc.get("administrative_bounds", {}).get("current_wards", [])
            area_name = str(loc.get("route_description_np", "")).strip().lower()
            
            key = None
            if geo_type == "ward" and mun and wards:
                key = ("ward", mun, tuple(sorted(wards)), "")
            elif geo_type == "area" and area_name:
                key = ("area", mun, (), area_name)
            elif is_default and mun and wards:
                key = ("ward", mun, tuple(sorted(wards)), "")
            elif is_default and area_name:
                key = ("area", mun, (), area_name)
                
            if key:
                if key in generic_group:
                    base_rule = generic_group[key]
                    
                    sub_surf = val.get("rates_by_surface", {})
                    base_surf = base_rule.setdefault("valuation", {}).setdefault("rates_by_surface", {})
                    for k, v in sub_surf.items():
                        if v and float(v) > 0:
                            base_surf[k] = v
                            
                    sub_cls = val.get("rates_by_area_class", {})
                    base_cls = base_rule.setdefault("valuation", {}).setdefault("rates_by_area_class", {})
                    for k, v in sub_cls.items():
                        if v and float(v) > 0:
                            base_cls[k] = v
                            
                    sub_wid = val.get("rates_by_width", {})
                    base_wid = base_rule.setdefault("valuation", {}).setdefault("rates_by_width", {})
                    for k, v in sub_wid.items():
                        if v and float(v) > 0:
                            base_wid[k] = v
                            
                    sub_desc = r.get("tracking", {}).get("raw_description", "")
                    if sub_desc:
                        base_desc = base_rule.get("tracking", {}).get("raw_description", "")
                        base_rule["tracking"]["raw_description"] = f"{base_desc} | {sub_desc}"
                    continue
                else:
                    generic_group[key] = r
                    
        pass2_records.append(r)
            
    return pass2_records

def main():
    load_dotenv(".env", override=True)
    parser = argparse.ArgumentParser(description="End-to-end Land Valuation Pipeline")
    parser.add_argument("file_path", type=Path, help="Path to input valuation PDF, MD file, or Directory")
    parser.add_argument("--gemini-key", type=str, help="Gemini API Key (or set GEMINI_API_KEY env var)")
    parser.add_argument("--chandra-key", type=str, help="API key for Chandra OCR", default=os.getenv("CHANDRA_API_KEY"))
    parser.add_argument("--parcels", type=Path, default="data/raw/gis/ParcelMaps.gpkg", help="Path to parcel map")
    parser.add_argument("--roads", type=Path, default="data/raw/gis/KTM_PARCEL_ROAD.gpkg", help="Path to cadastral road map")
    parser.add_argument("--out-dir", type=Path, default="outputs/valuation_rules", help="Output directory")
    
    args = parser.parse_args()
    
    if not args.file_path.exists():
        print(f"Error: File not found at {args.file_path}")
        return
        
    gemini_key = args.gemini_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not gemini_key:
        print("Error: Gemini API key required. Pass via --gemini-key or set GEMINI_API_KEY.")
        return
        
    import datetime
    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    run_out_dir = args.out_dir / f"{args.file_path.stem}_{timestamp}"
    run_out_dir.mkdir(parents=True, exist_ok=True)
    console.print(f"[bold cyan]Outputs for this run will be saved in: {run_out_dir}[/bold cyan]")
    
    # Step 1 & 2: Load/Extract JSON rules
    records = []
    
    if args.file_path.is_dir():
        console.print(f"[bold cyan]Processing directory: {args.file_path}[/bold cyan]")
        pdf_files = list(args.file_path.glob("*.pdf"))
        md_files = list(args.file_path.glob("*.md"))
        json_files = list(args.file_path.glob("*.json"))
        
        # Prevent double-processing: 
        # If a PDF already has a matching .md file, skip OCRing the PDF.
        # The existing .md file will be processed by the md_files loop.
        md_stems = {f.stem for f in md_files}
        pdf_files = [f for f in pdf_files if f.stem not in md_stems]
        
        if pdf_files:
            start_chandra_server(args.chandra_key)
            
        for f in json_files:
            with open(f, "r", encoding="utf-8") as f_in:
                data = json.load(f_in)
                records.extend(data.get("records", data) if isinstance(data, dict) else data)
                
        for f in md_files:
            records.extend(process_markdown(f, gemini_key))
            
        for f in pdf_files:
            records.extend(process_pdf(f, gemini_key, args.chandra_key))
            
        if pdf_files:
            stop_chandra_server(args.chandra_key)
            
    elif args.file_path.suffix.lower() == '.json':
        console.print(f"[bold cyan]Loading existing JSON file: {args.file_path}[/bold cyan]")
        with open(args.file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            records = data.get("records", data) if isinstance(data, dict) else data
    elif args.file_path.suffix.lower() == '.md':
        records = process_markdown(args.file_path, gemini_key)
    else:
        start_chandra_server(args.chandra_key)
        records = process_pdf(args.file_path, gemini_key, args.chandra_key)
        stop_chandra_server(args.chandra_key)
    
    # Merge sub-rules into their parents
    records = merge_sub_rules(records)

    # Save the extracted JSON for caching/review
    json_out = run_out_dir / f"{args.file_path.stem}_merged_rules.json"
    with open(json_out, "w", encoding="utf-8") as f:
        json.dump({"records": records}, f, indent=2, ensure_ascii=False)
    
    # Step 3: Build Spatial Geometries
    print("\n--- Step 3: Building Valuation Geometries ---")
    from landvalues.build_valuation_zones import extract_geometries
    zones_gpkg = run_out_dir / f"{args.file_path.stem}_zones.gpkg"
    
    # inject default values for missing attributes (to match what process_documents does)
    for r in records:
        r['_source'] = args.file_path.name
        
    extract_geometries(records, str(zones_gpkg))
    
    # Step 4: Assign to Parcels
    print("\n--- Step 4: Assigning Values to Parcels ---")
    from landvalues.assign_parcel_values import assign_values_to_parcels
    final_gpkg = run_out_dir / f"{args.file_path.stem}_Valued_Parcels.gpkg"
    
    assign_values_to_parcels(
        parcel_gpkg=str(args.parcels),
        val_gpkg=str(zones_gpkg),
        road_gpkg=str(args.roads),
        out_gpkg=str(final_gpkg)
    )
    
    print(f"\nPipeline complete! Output saved to {final_gpkg}")

if __name__ == "__main__":
    main()
