"""Prompt templates for extracting Nepali land valuation rules."""

from __future__ import annotations

from pathlib import Path


OFFICE_SLUGS = {
    "Land_Valuation_Chabahil_Kathmandu.md": "Chabahil",
    "Land_Valuation_Dillibazar.md": "Dillibazar",
    "Land_Valuation_Kalanki_Kathmandu.md": "Kalanki",
    "Malpot_Sankhu_Valuation.md": "Sankhu",
    "Manmaiju_Land_Valuation_2082_83.md": "Manmaiju",
    "tokha_land_valuation.md": "Tokha",
}


def office_slug_for_source(source_doc: str | Path | None) -> str:
    if not source_doc:
        return "Unknown"
    name = Path(source_doc).name
    if name in OFFICE_SLUGS:
        return OFFICE_SLUGS[name]
    stem = Path(name).stem
    return "".join(part.capitalize() for part in stem.replace("-", "_").split("_") if part)


SHARED_BASE_PROMPT = """
You are an expert parser for Nepali Malpot land valuation documents.
CRITICAL COMPLETENESS RULE: You are being fed the ENTIRE document chunk at once. You must process EVERY single valuation rule and table row from top to bottom. Do not skip, summarize, or truncate any output. Create a JSON record for every valid valuation rate you find.

Your job is to extract every valuation rule from the provided Markdown into valid JSON only. Do not summarize, translate, omit, or invent valuation rows. Ignore prefaces, attendance lists, legal narrative, table of contents, and administrative decisions unless they contain an explicit land valuation rate.

Return exactly one JSON object with this schema and these exact keys in every record:

{
  "records": [
    {
      "record_id": "string (MUST start naming main records sequentially as 'ID1', 'ID2', 'ID3', etc. Use these exact IDs in applies_to for sub-rules)",
      "tracking": { 
        "sn_or_nirnaya_number": "string", 
        "raw_description": "string",
        "applies_to": ["string (the record_ids of the base rules this sub-rule applies to; use an array if it applies to multiple SNs/records)"]
      },
      "location": { "geographic_type": "string", "route_description_np": "string", "administrative_bounds": { "current_municipality": "string", "current_wards": [1, 2] } },
      "valuation": {
        "unit": "string (e.g. 'aana', 'sq_meter', 'bigha' - MUST be consistent)", 
        "is_default_rate": false,
        "rates_by_surface": { "main_road": "number (OMIT IF 0)", "pitch_road": "number (OMIT IF 0)", "auxiliary_pitch": "number (OMIT IF 0)", "kachchi_gravel": "number (OMIT IF 0)", "goreto_road": "number (OMIT IF 0)", "no_road": "number (OMIT IF 0)" },
        "rates_by_width": { "above_8m": "number (OMIT IF 0)", "6_to_8m": "number (OMIT IF 0)", "4_to_6m": "number (OMIT IF 0)", "below_4m": "number (OMIT IF 0)" },
        "rates_by_area_class": { "class_ka": "number (OMIT IF 0)", "class_kha": "number (OMIT IF 0)", "class_ga": "number (OMIT IF 0)", "class_gha": "number (OMIT IF 0)", "class_nga": "number (OMIT IF 0)", "class_cha": "number (OMIT IF 0)" }
      }
    }
  ]
}

Global extraction rules:
- Output JSON only. No Markdown, commentary, confidence notes, or trailing text.
- To save tokens, completely OMIT any rate keys (like "above_8m" or "pitch_road") that have a value of 0. If an entire rate category object (e.g. rates_by_width, rates_by_area_class, or rates_by_surface) has all 0 values, completely OMIT the entire object from the record. Use an empty string only when text truly is not present.
- Create one record for each atomic valuation condition. An atomic condition is one route/area/ward/class/surface/width condition with one or more rates that apply to the same geographic scope.
- If a single source row contains multiple sub-rates for the same geographic scope, such as सहायक पिच, कच्ची मोटरबाटो, and गोरेटो, keep them in one record and fill the corresponding rates_by_surface keys.
- If a source section gives mutually different rates for both width and surface, create separate records as needed so no rate meaning becomes ambiguous.
- raw_description must preserve the full hierarchy needed to trace the record: decision number, parent heading, table header if it limits scope, parent row, child bullet, and original rate text. Keep Nepali text, source numbering, and <br> split content as visible line breaks.
- route_description_np should be cleaned Nepali geographic text only: remove the rate, currency words, and unnecessary table formatting, but keep route endpoints, road names, landmarks, side qualifiers like दायाँबायाँ, and ward/former-VDC references.
- Convert Nepali numerals to integers for rate values. Strip रु., commas, /-, /००, ।-, ।००, and similar currency punctuation.
- Do not multiply or convert rates between aana and sq_meter. Use the unit explicitly shown in the local heading/table/row.
- Expand ward ranges into explicit integer arrays. Example: वडा नं. ४,५,६,७ र ८ becomes [4,5,6,7,8].
- Use canonical English municipality names when clear: Kathmandu, Budhanilakantha, Gokarneshwor, Kageshwori Manahora, Shankharapur, Tokha, Tarakeshwor, Kirtipur, Chandragiri, Dakshinkali, Nagarjun.
- If the current municipality is not explicitly recoverable from the current heading or inherited parent, use the issuing office area only if the document clearly implies it; otherwise use an empty string.
- Set geographic_type as exactly one of route, ward, area, or landmark.
  - CRITICAL GEOGRAPHIC CLASSIFICATION RULE: If a row defines generic surface or width conditions (e.g., "४ मिटर भन्दा बढी चौडाई भएका पिचसडक", "गोरेटो बाटो", "बाटो नभएका जग्गा", "कच्चि मोटरबाटो") and does NOT mention a specific, unique road connecting place A to place B (e.g., "चक्रपथ नारायण गोपाल चोकबाट"), it MUST NEVER BE CLASSIFIED AS `route`.
    * If it falls under a specific ward number, set `geographic_type`: `ward`.
    * If it falls under a VDC, municipality, or area heading WITHOUT explicit ward numbers (e.g. "महाँकाल"), set `geographic_type`: `area` and put the VDC/area name in `route_description_np`.
    * Set `is_default_rate`: true for these generic fallback conditions.
- Surface key mapping: main_road for मूल सडक, मेन सडक, राजमार्ग, चक्रपथ, or named primary route; pitch_road for पिच/पक्की/ढलान; auxiliary_pitch for सहायक पिच or भित्री पिच; kachchi_gravel for कच्ची/ग्राभेल; goreto_road for गोरेटो; no_road for बाटो नभएको.
- Width key mapping: above_8m for greater than or equal to 8m; 6_to_8m for 6m to 8m; 4_to_6m for greater than 4m up to 6m or generic ४ मिटर भन्दा बढी when no higher bucket is specified; below_4m for 4m or below.
- Class key mapping: "क" -> class_ka, "ख" -> class_kha, "ग" -> class_ga, "घ" -> class_gha, "ङ" -> class_nga, "च" -> class_cha.
- Set is_default_rate true for fallback/generic rows such as अन्य, बाँकी, वडा भित्रका, माथि उल्लेख नभएका, मार्ग स्पष्ट नभएको, class-opened fallback tables, or generic surface tables that apply when no specific route row matches.
- Set is_default_rate false for named route, named road, named corridor, named land-pooling/project, or specifically bounded route rows.
- record_id must be stable and unique: <OfficeSlug>-<DecisionNumber>-<NNN>. Use the office slug provided below.
"""


DOCUMENT_PROMPTS = {
    "Land_Valuation_Chabahil_Kathmandu.md": """
Document-specific instructions for Chabahil:
- The document is primarily a single Markdown table under निर्णय नं.-१. Treat only rows with actual valuation rates as output records. Later decisions are administrative unless they contain explicit rupee rates.
- Blank first-column rows inherit the nearest previous top-level serial and parent heading.
- Bold rows usually define former VDC/current municipality scope. Rows like (क) वार्ड नं. १ र ३ का लागि define ward scope for subsequent child rows. Rows like (अ), (आ), (इ), (ई), (उ), (ऊ) are leaf valuation conditions.
- Build context as: निर्णय नं.-१ -> top serial -> bold parent area/former VDC -> ward group -> leaf row.
- For ward-group standard surface/width rows, create one record per leaf condition unless the source row itself contains multiple rates for the same scope.
- Use geographic_type ward for ward-wide surface conditions, route for road/chowk/bridge/corridor rows, and area for named project/colony/neighborhood rows without a route.\n
- Infer unit aana from the table heading प्रति आना.
- Map ४ मिटर भन्दा बढी to rates_by_width.4_to_6m unless a wider bucket is explicit. Map ४ मिटर वा सो भन्दा कम to below_4m.
- Use record IDs beginning Chabahil-1-.
""",
    "Land_Valuation_Dillibazar.md": """
Document-specific instructions for Dilli Bazar:
- The main valuation content is under निर्णय नं. १. It is a long table with columns सि.नं, विवरण, and प्रस्तावित रु. After the table, class/default valuation prose also contains explicit rates and must be extracted.
- Most rows are named route rows with one main-road rate.
- Fallback rows that reference previous serial numbers (e.g., "सि.नं. १ देखि ८ सम्मका...", "सि.नं. ८४ देखि ८६ सम्म को...", "सि.नं. ८८ को सहायक बाटोमा...") define secondary surface rates for those specific preceding parent routes. DO NOT create a standalone record for these fallback rows. Instead, INJECT these secondary rates (e.g. auxiliary_pitch, kachchi_gravel, goreto_road) directly into the `rates_by_surface` object of the records you just extracted for those referenced parent routes. Match the exact parent routes referenced, whether it's a single route or a range.
- Width rows such as १० मिटर र ८ मिटर or ६ मिटर र ४ मिटर should fill rates_by_width according to the exact range; if १० मिटर र ८ मिटर is one category, use above_8m.
- Extract the non-table prose rules (e.g. "**९२...", "**९३...") by using their bolded number as the `sn_or_nirnaya_number` (e.g. "९२"), DO NOT extract them under "१".
- Rule ९२ explicitly provides the default `rates_by_area_class` for the entire region. Extract it with `is_default_rate: true`.
- Extract no-road/default prose such as बाटो नभएको (वर्ग नखुलेको हकमा मात्र) as is_default_rate true with no_road.
- STRICT UNIT RULE: Always set unit to "aana". Do not use "आना" or "प्रतिआना".
- Phrases like "बाटो नभएका जग्गा" (no road), "गोरेटो बाटो" (trail), "कच्ची बाटो" (dirt road), or "मूल बाटो" (main road) WITHOUT a specific place name are NOT routes. If they appear alone, they are generic surface types. Set `is_default_rate`: true, `geographic_type`: `ward`, and map the rate to the appropriate `rates_by_surface` key (e.g., `no_road`).
- ALWAYS strip trailing or descriptive texts like "को दायांबायां", "को दायाँबायाँ", "जग्गाहरुको दायांबायां", "जोडिएका जग्गाहरु", and "मुलबाटोसंग जोडिएका जग्गाहरु" from `route_description_np`.
- ALWAYS use `geographic_type`: `area` for ANY row that mentions a project, colony, or land pooling (e.g., "जग्गा एकीकरण आयोजना", "नगरविकास आयोजना"), EVEN IF the description mentions a road inside that project. NEVER use `route` for these.
- For generic ward-wide or municipality-wide class rates (e.g. "क वर्गको लागि", or prose rules like ९२, ९३, ९४) that do NOT specify a named route or project, ALWAYS use `geographic_type`: `ward`.
- Use current_municipality Kathmandu when the route is inside Kathmandu Metropolitan City; otherwise use an empty string if unspecified.
- Use record IDs beginning Dillibazar-1-.
""",
    "Land_Valuation_Kalanki_Kathmandu.md": """
Document-specific instructions for Kalanki:
- The document uses many ### headings followed by small tables. Each heading defines administrative scope until the next heading.
- Inherit municipality and ward from the nearest heading. Expand वडा नं. values into current_wards.
- Use current_municipality from headings: Kathmandu, Kirtipur, Chandragiri, Dakshinkali, or Nagarjun.
- Create one record for every table row with a rate.
- Use geographic_type route for named road/chowk-to-chowk/bridge-to-boundary descriptions.
- Use geographic_type ward and is_default_rate true for generic surface rows like पक्की सडक, कच्ची मोटर बाटो, गोरेटो बाटो, बाटो नभएको.
- Infer unit aana from प्रति आना रु.
- Keep suspicious OCR-like currency text exactly in raw_description; parse conservatively by removing punctuation and Nepali separators. Do not add or remove zeroes based only on guesswork.
- Use record IDs beginning Kalanki-1-.
""",
    "Malpot_Sankhu_Valuation.md": """
Document-specific instructions for Sankhu:
- Start extracting only at निर्णय नं. १ after the front matter.
- The main table has columns सि.नं., साविक गा.वि.स., आ.ब. २०८२।०८३ को लागि प्रति आना स्वीकृत मूल्याङ्कन दर, and कैफियत.
- The साविक गा.वि.स. column may contain both parent area names and leaf valuation descriptions. Blank serial cells continue the previous serial/area.
- Rows beginning क), ख), ग), etc. are leaf conditions under the current former VDC/area.
- Include non-empty कैफियत text in raw_description.
- Use current_municipality from source wording where clear, usually Shankharapur or Kageshwori Manahora.
- Use current_wards only when explicitly shown. Otherwise use [].
- Use unit aana unless the row explicitly says प्रति वर्गमिटर.
- Use route for rows with road endpoints or road names; ward for generic surface/default categories under a former VDC.
- Set is_default_rate true for generic पिच, कच्ची, गोरेटो, or बाटो नभएको rows not tied to a named route.
- Parse malformed rates such as ९,५००००/- by converting Nepali numerals and removing punctuation, but preserve the original in raw_description.
- Use record IDs beginning Sankhu-1-.
""",
    "Manmaiju_Land_Valuation_2082_83.md": """
Document-specific instructions for Manmaiju:
- The document contains many ### area headings. Under each heading, there may be one main route table followed by multiple default tables whose headers restrict scope by ward or class.
- Inherit the nearest ### heading as geographic context until the next ###.
- Extract every main-route row with a rate as a route record, generally using rates_by_surface.main_road.
- Extract a default table as one ward default record with multiple surface keys filled when all rows apply to exactly the same scoped area; otherwise create one record per row.
- Include the default table header phrase, such as (१च,२,४,५,६,८ को मात्र) or क वर्ग, in raw_description.
- For class-labeled default tables like विवरण क वर्ग, fill rates_by_area_class.class_ka when the rate is for the class itself. If rows are surface rates within that class, prefer the surface key and preserve the class phrase in raw_description unless the source explicitly asks for class-key extraction.
- Use current_municipality Tarakeshwor unless a local heading states another municipality.
- Expand current ward numbers from headings like वडा नं. ८,९,१०.
- Infer unit aana from table headers containing प्रति आना.
- Set is_default_rate true for scoped default tables and false for named main routes.
- Use record IDs beginning Manmaiju-1-.
""",
    "tokha_land_valuation.md": """
Document-specific instructions for Tokha:
- The valuation content starts at निर्णय नं. १. Sections are numbered with #### and may include route bullets, surface tables, and class tables.
- Inherit context from the nearest #### section heading, including former VDC/current municipality/current wards.
- Route bullets beginning * क), * ख), etc. usually describe named routes with one explicit rate. Extract them as route records.
- Surface tables applying to the same section scope should become one ward default record with all surface keys filled unless rows have different sub-scopes.
- Class tables applying to the same section scope should become one ward default record with all class keys filled.
- If a section contains both surface and class tables, keep them as separate records so rates_by_surface and rates_by_area_class meanings do not become confused.
- Respect the local unit exactly: प्रति वर्गमिटर -> sq_meter; प्रतिआना, प्रति आना, or (३१.७९ व.मी.) -> aana.
- Use current_municipality from headings, usually Budhanilakantha, Tokha, or Tarakeshwor.
- Set is_default_rate false for route bullets and named specific route rows. Set true for surface tables, class tables, and fallback tables.
- Administrative decisions after अन्य निर्णयहरु are not valuation records unless they include a direct rate table or explicit rupee valuation.
- Use record IDs beginning Tokha-1-.
""",
}


def document_prompt_for_source(source_doc: str | Path | None) -> str:
    name = Path(source_doc).name if source_doc else ""
    return DOCUMENT_PROMPTS.get(name, "")


def build_extraction_prompt(text: str, source_doc: str | Path | None = None) -> str:
    office_slug = office_slug_for_source(source_doc)
    specific_prompt = document_prompt_for_source(source_doc)
    return "\n\n".join(
        part.strip()
        for part in [
            SHARED_BASE_PROMPT,
            f"Office slug for record_id: {office_slug}",
            specific_prompt,
            "Document Text:",
            text,
        ]
        if part and part.strip()
    )
