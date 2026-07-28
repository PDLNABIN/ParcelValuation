# Valuation Document Extraction Prompts

This guide was prepared after reviewing the six Markdown valuation source documents in `data/raw/valuation_docs`.

Use the same JSON schema for every source. For a given document, combine:

1. The shared base prompt.
2. The matching document-specific prompt.
3. The full Markdown document text.

## Document Format Analysis

| Source document | Observed format | Extraction risk |
| :--- | :--- | :--- |
| `Land_Valuation_Chabahil_Kathmandu.md` | One large `निर्णय नं.-१` Markdown table with former VDC/current municipality parent rows, child ward groups, route rows, and road-surface/width rows. Later decisions are mostly administrative. | Blank `सि.नं` cells inherit parent context; nested bullets inside table rows must be preserved in `raw_description`. |
| `Land_Valuation_Dillibazar.md` | Long route table under `निर्णय नं. १`; some rows have `<br>` separated sub-rates for helper roads; later class/default sections are written as numbered prose. | Rows like `सि.नं. १ देखि ८ सम्मका सहायक बाटो...` contain multiple rates in one cell and must be expanded into surface keys without losing the serial range. |
| `Land_Valuation_Kalanki_Kathmandu.md` | Many heading-scoped small tables. Headings identify municipality/ward/former VDC; rows are mostly single route or surface defaults. | OCR-like currency strings may miss punctuation or have too many zeroes; keep raw text and parse conservatively. |
| `Malpot_Sankhu_Valuation.md` | Front matter plus `निर्णय नं. १` table grouped by former VDC/area. It includes a `कैफियत` column and mixed route/default rows. | Table cells may have malformed rates such as `९,५००००/-`; normalize numerals but keep verbatim source in `raw_description`. |
| `Manmaiju_Land_Valuation_2082_83.md` | Many `###` area headings, followed by main-route tables and repeated default tables scoped to ward/class subsets. | Several default tables apply only to ward/class lists in the table header; that header is part of the rule and must be included in `raw_description`. |
| `tokha_land_valuation.md` | `निर्णय नं. १` contains numbered `####` former-VDC/current-ward sections. Some sections are per square meter, others per aana; route bullets precede surface/class tables. | Unit changes within the same document; class-rate tables and surface-rate tables can coexist in the same section. |

## Shared Base Prompt

```text
You are an expert parser for Nepali Malpot land valuation documents.

Your job is to extract every valuation rule from the provided Markdown into valid JSON only. Do not summarize, translate, omit, or invent valuation rows. Ignore prefaces, attendance lists, legal narrative, table of contents, and administrative decisions unless they contain an explicit land valuation rate.

Return exactly one JSON object with this schema and these exact keys in every record:

{
  "records": [
    {
      "record_id": "string unique ID (e.g., 'Chabahil-1-001')",
      "tracking": {
        "sn_or_nirnaya_number": "string (exact सि.नं. or निर्णय नं.)",
        "raw_description": "string (unmodified source text with full hierarchical bullets)"
      },
      "location": {
        "geographic_type": "string ('route', 'area', 'landmark', or 'ward')",
        "route_description_np": "string (cleaned geographic path description)",
        "administrative_bounds": {
          "current_municipality": "string",
          "current_wards": [1, 2]
        }
      },
      "valuation": {
        "unit": "string ('aana', 'sq_meter', etc.)",
        "is_default_rate": false,
        "rates_by_surface": {
          "main_road": 0,
          "pitch_road": 0,
          "auxiliary_pitch": 0,
          "kachchi_gravel": 0,
          "goreto_road": 0,
          "no_road": 0
        },
        "rates_by_width": {
          "above_8m": 0,
          "6_to_8m": 0,
          "4_to_6m": 0,
          "below_4m": 0
        },
        "rates_by_area_class": {
          "class_ka": 0,
          "class_kha": 0,
          "class_ga": 0,
          "class_gha": 0,
          "class_nga": 0,
          "class_cha": 0
        }
      }
    }
  ]
}

Global extraction rules:
- Output JSON only. No Markdown, commentary, confidence notes, or trailing text.
- Keep all schema keys in every record. Use `0` for numeric rate keys that do not apply. Use an empty string only when text truly is not present.
- Create one record for each atomic valuation condition. An atomic condition is one route/area/ward/class/surface/width condition with one or more rates that apply to the same geographic scope.
- If a single source row contains multiple sub-rates for the same geographic scope, such as `सहायक पिच`, `कच्ची मोटरबाटो`, and `गोरेटो`, keep them in one record and fill the corresponding `rates_by_surface` keys.
- If a source section gives mutually different rates for both width and surface, create separate records as needed so no rate meaning becomes ambiguous.
- `raw_description` must preserve the full hierarchy needed to trace the record: decision number, parent heading, table header if it limits scope, parent row, child bullet, and original rate text. Keep Nepali text, source numbering, and `<br>` split content as visible line breaks.
- `route_description_np` should be cleaned Nepali geographic text only: remove the rate, currency words, and unnecessary table formatting, but keep route endpoints, road names, landmarks, side qualifiers like `दायाँबायाँ`, and ward/former-VDC references.
- Convert Nepali numerals to integers for rate values. Strip `रु.`, commas, `/-`, `/००`, `।-`, `।००`, and similar currency punctuation.
- Do not multiply or convert rates between `aana` and `sq_meter`. Use the unit explicitly shown in the local heading/table/row.
- Expand ward ranges into explicit integer arrays. Example: `वडा नं. ४,५,६,७ र ८` becomes `[4,5,6,7,8]`.
- Use canonical English municipality names when clear: `Kathmandu`, `Budhanilakantha`, `Gokarneshwor`, `Kageshwori Manahora`, `Shankharapur`, `Tokha`, `Tarakeshwor`, `Kirtipur`, `Chandragiri`, `Dakshinkali`, `Nagarjun`.
- If the current municipality is not explicitly recoverable from the current heading or inherited parent, use the issuing office area only if the document clearly implies it; otherwise use an empty string.
- Set `geographic_type` as:
  - `route` for roads, paths, corridors, route endpoints, bridge-to-chowk descriptions, and right/left road-side land.
  - `ward` for whole ward/former-VDC/default surface or class rates.
  - `area` for named settlements, colonies, land pooling/project areas, or broad neighborhoods.
  - `landmark` only when the rule applies to land around a specific point landmark rather than a route.
- Surface key mapping:
  - `main_road`: `मूल सडक`, `मेन सडक`, `राजमार्ग`, `चक्रपथ`, corridor main route, named primary route.
  - `pitch_road`: `पिच`, `पक्की`, `ढलान` when used as a paved road category.
  - `auxiliary_pitch`: `सहायक पिच`, `भित्री पिच`, inner paved road, helper route.
  - `kachchi_gravel`: `कच्ची`, `कच्ची मोटरबाटो`, `ग्राभेल`, unpaved motor road.
  - `goreto_road`: `गोरेटो`.
  - `no_road`: `बाटो नभएको`.
- Width key mapping:
  - `above_8m`: explicitly greater than 8m, or 8m and above.
  - `6_to_8m`: 6m to 8m.
  - `4_to_6m`: greater than 4m up to 6m, or generic `४ मिटर भन्दा बढी` when no higher bucket is specified.
  - `below_4m`: 4m or below.
- Class key mapping: `"क"` -> `class_ka`, `"ख"` -> `class_kha`, `"ग"` -> `class_ga`, `"घ"` -> `class_gha`, `"ङ"` -> `class_nga`, `"च"` -> `class_cha`.
- Set `is_default_rate: true` for fallback/generic rows such as `अन्य`, `बाँकी`, `वडा भित्रका`, `माथि उल्लेख नभएका`, `मार्ग स्पष्ट नभएको`, class-opened fallback tables, or generic surface tables that apply when no specific route row matches.
- Set `is_default_rate: false` for named route, named road, named corridor, named land-pooling/project, or specifically bounded route rows.
- `record_id` must be stable and unique: `<OfficeSlug>-<DecisionNumber>-<NNN>`, for example `Chabahil-1-001`. Use ASCII office slugs: `Chabahil`, `Dillibazar`, `Kalanki`, `Sankhu`, `Manmaiju`, `Tokha`.
- Number records in document order using three digits.

Now apply the document-specific instructions below and parse the document text.
```

## Prompt 1: Chabahil Table With Nested Parent Rows

Use for: `Land_Valuation_Chabahil_Kathmandu.md`

```text
Document-specific instructions for Chabahil:

The document is primarily a single Markdown table under `निर्णय नं.-१`. Treat only rows with actual valuation rates as output records. Later `निर्णय नं.-२` onward are administrative unless they contain explicit rupee rates.

Important structure:
- The first column may contain a top-level serial such as `१`, `२`, `६,७,८`, etc.
- Blank first-column rows inherit the nearest previous top-level serial and parent heading.
- Bold rows in the description column usually define former VDC/current municipality scope, for example `कपन ... हाल बुढानीलकण्ठ नगरपालिका`.
- Rows like `(क) वार्ड नं. १ र ३ का लागि` define ward scope for subsequent child rows.
- Rows like `(अ)`, `(आ)`, `(इ)`, `(ई)`, `(उ)`, `(ऊ)` are leaf valuation conditions.

Extraction strategy:
- Build context as you scan down the table: `निर्णय नं.-१` -> top serial -> bold parent area/former VDC -> ward group -> leaf row.
- For leaf rows with one rate, create one record.
- For ward-group standard surface/width rows, do not collapse all six child rows into a single ambiguous record. Create one record per leaf condition unless the source row itself contains multiple rates for the same scope.
- Use `geographic_type: "ward"` for ward-wide surface conditions like `वार्ड नं. १ र ३ का लागि`.
- Use `geographic_type: "route"` for route rows naming roads/chowks/bridges/corridors.
- Use `geographic_type: "area"` for named project/colony/neighborhood rows without a route.
- Infer `unit: "aana"` from the table heading `प्रति आना`.
- Map `४ मिटर भन्दा बढी` to `rates_by_width.4_to_6m` unless the row explicitly states a wider bucket. Map `४ मिटर वा सो भन्दा कम` to `below_4m`.
- For main road route rows, place the rate in `rates_by_surface.main_road`.
- For generic `पिचसडक`, place the rate in `pitch_road`; for `कच्चि मोटरबाटो`, use `kachchi_gravel`; for `गोरेटो`, use `goreto_road`; for `बाटो नभएका`, use `no_road`.
- Preserve all inherited hierarchy in `raw_description`, for example: `निर्णय नं.-१ > १ कपन ... > (क) वार्ड नं. १ र ३ का लागि > (अ) ... १४,००,०००।-`.
- Use record IDs like `Chabahil-1-001`, `Chabahil-1-002`, etc.
```

## Prompt 2: Dilli Bazar Route Table With `<br>` Helper Rates

Use for: `Land_Valuation_Dillibazar.md`

```text
Document-specific instructions for Dilli Bazar:

The main valuation content is under `निर्णय नं. १`. It is a long Markdown table with columns `सि.नं`, `विवरण`, and `प्रस्तावित रु.`. After the table, class/default valuation prose also contains explicit rates and must be extracted.

Important structure:
- Most rows are named route rows and contain one main-road rate.
- Some rows describe helper roads for a previous serial range, for example `सि.नं. १ देखि ८ सम्मका सहायक बाटोमा परेका जग्गाहरुको हकमा<br>सहायक पिच<br>कच्ची मोटरबाटो<br>गोरेटो`.
- In those rows, the rate cell also uses `<br>` with the same order of rates. Align labels and rates by position.
- Some rows contain width-based rates, such as `१० मिटर र ८ मिटर`, `६ मिटर र ४ मिटर`.
- After the main table, sections like `"क" वर्गको लागि`, `"ख" वर्गको लागि`, etc. are class-based default rates and should fill `rates_by_area_class`.

Extraction strategy:
- Named route rows with one rate: create one `route` record and put the rate in `rates_by_surface.main_road`, unless the text explicitly says `पिच` but not `मूल`, in which case use `pitch_road`.
- Helper-range rows with multiple `<br>` rates: create one `ward` or `route` record for the referenced serial range. Put `सहायक पिच` in `auxiliary_pitch`, `कच्ची मोटरबाटो` in `kachchi_gravel`, and `गोरेटो` in `goreto_road`. Keep the referenced range in `raw_description` and `route_description_np`.
- Width rows with multiple `<br>` rates: put 10m/8m in `above_8m` when the wording means 8m or greater; put 6m/4m in `4_to_6m` or `6_to_8m` according to the exact range. If the text lists `१० मिटर र ८ मिटर` as one category, use `above_8m`.
- For class sections, create one default `ward` or `area` record per municipality/area scope if the scope is clear. Fill only the matching class key(s). If all six classes appear as one contiguous block for the same scope, they may be one record with all six `rates_by_area_class` keys filled.
- Extract the final no-road/default row such as `बाटो नभएको (वर्ग नखुलेको हकमा मात्र)` as `is_default_rate: true` with `rates_by_surface.no_road`.
- Infer `unit: "aana"` from `प्रति आना` in the decision paragraph unless a local row says otherwise.
- Administrative bounds may be broad Kathmandu urban areas. Use `current_municipality: "Kathmandu"` when the route is inside Kathmandu Metropolitan City; otherwise use an empty string if the row does not specify a municipality.
- Use record IDs like `Dillibazar-1-001`, `Dillibazar-1-002`, etc.
```

## Prompt 3: Kalanki Heading-Scoped Small Tables

Use for: `Land_Valuation_Kalanki_Kathmandu.md`

```text
Document-specific instructions for Kalanki:

The document uses many `###` headings followed by small Markdown tables. Each heading defines the administrative scope for the following table until the next heading. Most rows have columns `सि.नं.`, `विवरण`, and `प्रति आना रु.`.

Important structure:
- Headings such as `ख. काठमाडौ महानगरपालिका वडा नं. १३...`, `चन्द्रागिरी न.पा. (साविक तिनथाना गा.वि.स.)`, `दक्षिणकाली न.पा.`, and `नागार्जुन न.पा.` are part of the rule context.
- Some rows are specific routes; others are generic rows like `पक्की सडक`, `कच्ची सडक`, `गोरेटो बाटो`, and `बाटो नभएको`.
- Some rates are OCR-like strings with inconsistent punctuation, for example `/००`, `।००`, or long digit runs.

Extraction strategy:
- For every table row with a rate, create one record.
- Inherit municipality and ward from the nearest heading. If the heading says `वडा नं. १३`, set `current_wards: [13]`. If it says a former VDC without current ward, leave `current_wards: []`.
- Use `current_municipality` from the heading: `Kathmandu`, `Kirtipur`, `Chandragiri`, `Dakshinkali`, or `Nagarjun`.
- Use `geographic_type: "route"` for named roads/chowk-to-chowk/bridge-to-boundary descriptions.
- Use `geographic_type: "ward"` and `is_default_rate: true` for generic surface rows that apply across the heading scope.
- Map route rows that mention `मुल सडक`, `राजपथ`, or named primary route to `main_road`.
- Map generic rows `पक्की सडक`, `कच्ची मोटर बाटो`, `गोरेटो बाटो`, and `बाटो नभएको` to the corresponding surface keys.
- Infer `unit: "aana"` from `प्रति आना रु.`.
- Keep suspicious currency text exactly in `raw_description`; still parse the most plausible integer rate by removing punctuation and Nepali digit separators. Do not add or remove zeroes based only on guesswork.
- Use record IDs like `Kalanki-1-001`, `Kalanki-1-002`, etc.
```

## Prompt 4: Sankhu Former-VDC Table With Remarks Column

Use for: `Malpot_Sankhu_Valuation.md`

```text
Document-specific instructions for Sankhu:

The valuation content begins at `निर्णय नं. १`, after long front matter. The main table has columns like `सि.नं.`, `साविक गा.वि.स.`, `आ.ब. २०८२।०८३ को लागि प्रति आना स्वीकृत मूल्याङ्कन दर`, and `कैफियत`.

Important structure:
- The `साविक गा.वि.स.` column may contain both parent area names and leaf valuation descriptions.
- Blank serial cells usually continue the previous serial/area.
- Rows beginning with Nepali subletters like `क)`, `ख)`, `ग)`, etc. are leaf conditions under the current former VDC/area.
- The `कैफियत` column can restrict or clarify the condition; include it in `raw_description` when non-empty.

Extraction strategy:
- Start extracting only at `निर्णय नं. १`.
- Build context from the current former VDC/area row, then extract each child row with a rate.
- Use `current_municipality` from the source wording where clear: usually `Shankharapur` or `Kageshwori Manahora` depending on the parent area.
- Use `current_wards` only when explicitly shown in the table/heading; otherwise use an empty array.
- Use `unit: "aana"` unless the row explicitly says `प्रति वर्गमिटर`.
- Use `geographic_type: "route"` for rows with road endpoints or road names.
- Use `geographic_type: "ward"` for generic surface/default categories under a former VDC.
- Set `is_default_rate: true` for generic rows such as all remaining `पिच`, `कच्ची`, `गोरेटो`, or `बाटो नभएको` rates that are not tied to a named route.
- The table contains malformed rates such as `९,५००००/-`; parse by converting Nepali numerals and removing punctuation, but preserve the exact original in `raw_description`.
- Use record IDs like `Sankhu-1-001`, `Sankhu-1-002`, etc.
```

## Prompt 5: Manmaiju Area Headings With Scoped Default Tables

Use for: `Manmaiju_Land_Valuation_2082_83.md`

```text
Document-specific instructions for Manmaiju:

The document contains many `###` area headings such as `काभ्रेस्थली`, `फुटुङ`, `जितपुरफेदी`, `गोलढुङ्गा`, `मनमैजु`, and `धर्मस्थली`. Under each heading, there may be one main route table followed by multiple default tables whose headers restrict the scope by ward or class.

Important structure:
- The heading often contains current municipality and ward, for example `(हाल तारकेश्वर नगरपालीका वडा नं. २)`.
- Main route tables have numbered rows with named route descriptions and one rate.
- Default tables have headers like `विवरण (१च,२,४,५,६,८ को मात्र)` or `विवरण क वर्ग`; these scope phrases are essential.
- Some headings split the same former VDC into multiple current ward groups.

Extraction strategy:
- Inherit the nearest `###` heading as geographic context until the next `###`.
- Extract every main-route row with a rate as a `route` record, generally putting the rate in `rates_by_surface.main_road`.
- Extract every default table as either:
  - one record with multiple `rates_by_surface` keys filled when the table lists default surfaces for exactly the same scoped area, or
  - one record per row when the rows are not the same geographic scope.
- Include the default table header phrase, such as `(१च,२,४,५,६,८ को मात्र)` or `क वर्ग`, in `raw_description`.
- For class-labeled default tables like `विवरण क वर्ग`, fill `rates_by_area_class.class_ka` when the rate is for the class itself. If the table lists surface rates within that class, fill both the applicable surface key and the applicable class key only when the source clearly ties the surface to that class; otherwise prefer the surface key and preserve the class phrase in `raw_description`.
- Use `current_municipality: "Tarakeshwor"` unless the local heading states another municipality.
- Expand current ward numbers from headings like `वडा नं. ८,९,१०`.
- Infer `unit: "aana"` from table headers containing `प्रति आना`.
- Set `is_default_rate: true` for the scoped default tables; `false` for named main routes.
- Use record IDs like `Manmaiju-1-001`, `Manmaiju-1-002`, etc.
```

## Prompt 6: Tokha Mixed Unit, Bullet Route, Surface, And Class Tables

Use for: `tokha_land_valuation.md`

```text
Document-specific instructions for Tokha:

The valuation content starts at `निर्णय नं. १`. Sections are numbered with `####`, for example `१. साविक गा.वि.स.हरु/नगरपालिका खड्का भद्रकाली...`, `२. टोखा चण्डेश्वरी...`, `४. धापासी...`. Each section may include route bullets, surface tables, and class tables.

Important structure:
- Some sections are `प्रति वर्गमिटर`; others are `प्रति आना`. Unit can change inside the document and even near the same former VDC.
- Bullet rows beginning `* क)`, `* ख)`, etc. often describe named routes with one explicit rate.
- Surface tables have `विवरण` rows like `मेन पिच`, `सहायक पिच`, `कच्ची मोटरबाटो`, `गोरेटो`, and `बाटो नभएका`.
- Class tables have a `वर्ग` column with `"क"`, `"ख"`, `"ग"`, `"घ"`, `"ङ"`, `"च"`.

Extraction strategy:
- Inherit context from the nearest `####` section heading, including former VDC/current municipality/current wards.
- For route bullets with explicit rates, create `route` records. Use `main_road` if the bullet says `मूल सडक` or named primary road; otherwise use `pitch_road` or the appropriate surface if stated.
- For surface tables applying to the same section scope, create one `ward` default record with all surface keys filled, unless rows have different sub-scopes.
- For class tables applying to the same section scope, create one `ward` default record with all class keys filled.
- If a section contains both surface and class tables, keep them as separate records so `rates_by_surface` and `rates_by_area_class` meanings do not become confused.
- Respect unit exactly from the local table heading or bullet text:
  - `प्रति वर्गमिटर` -> `unit: "sq_meter"`.
  - `प्रतिआना`, `प्रति आना`, or `(३१.७९ व.मी.)` -> `unit: "aana"`.
- Use `current_municipality` from headings: usually `Budhanilakantha`, `Tokha`, or `Tarakeshwor`.
- Set `is_default_rate: false` for route bullets and named specific route rows.
- Set `is_default_rate: true` for surface tables, class tables, and other fallback tables.
- Administrative decisions after `### अन्य निर्णयहरु` are not valuation records unless they include a direct rate table or explicit rupee valuation.
- Use record IDs like `Tokha-1-001`, `Tokha-1-002`, etc.
```

