from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import pandas as pd


NEPALI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
MAX_REASONABLE_RATE_PER_AANA = 5_000_000


def repair_text(text: str) -> str:
    if "à¤" not in text and "à¥" not in text:
        return text
    try:
        return text.encode("cp1252").decode("utf-8")
    except UnicodeError:
        return text


def clean_cell(value: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    value = re.sub(r"\*\*(.*?)\*\*", r"\1", value)
    value = value.replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", value).strip()


def split_markdown_row(line: str) -> list[str]:
    return [clean_cell(cell) for cell in line.strip().strip("|").split("|")]


def is_separator_row(cells: list[str]) -> bool:
    return all(re.fullmatch(r":?-{3,}:?", cell.strip()) for cell in cells if cell.strip())


def has_rate(value: str) -> bool:
    normalized = value.translate(NEPALI_DIGITS)
    return bool(re.search(r"\d", normalized)) and not re.fullmatch(r"[-.।\s]*", normalized)


def is_header_row(cells: list[str]) -> bool:
    joined = " ".join(cells)
    header_terms = ["सि.नं", "सि.नं.", "विवरण", "मूल्यांकन", "प्रस्तावित", "प्रति आना", "रु."]
    return sum(1 for term in header_terms if term in joined) >= 2


def parse_rate_value(value: str) -> tuple[int | None, str]:
    normalized = value.translate(NEPALI_DIGITS).strip()
    normalized = normalized.replace(",", "").replace(" ", "")
    has_decimal_marker = bool(re.search(r"[।/]", normalized))

    # Nepali valuation tables often format rupees as १२५००००।००,
    # १२५००००/००, or १२,५०,०००/-. Keep only the rupee portion.
    amount = re.split(r"[।/]", normalized, maxsplit=1)[0]
    digits = re.sub(r"[^\d]", "", amount)
    if not digits:
        return None, "rate_digits_missing"

    rate = int(digits)
    note = ""
    if not has_decimal_marker and rate > MAX_REASONABLE_RATE_PER_AANA:
        original_rate = rate
        trim_count = 3 if len(digits) >= 9 else 2
        if len(digits) > trim_count and digits.endswith("0" * trim_count):
            digits = digits[:-trim_count]
            rate = int(digits)
        if rate != original_rate:
            note = "trimmed_trailing_zeros_likely_missing_decimal_marker"

    return rate, note


def parse_rate(value: str) -> int | None:
    rate, _ = parse_rate_value(value)
    return rate


def split_multiline_rate(condition: str, rate: str) -> list[tuple[str, str]]:
    condition_parts = [part.strip() for part in re.split(r"\s*\n\s*", condition) if part.strip()]
    rate_parts = [part.strip() for part in re.split(r"\s*\n\s*", rate) if part.strip()]
    if len(condition_parts) > 1 and len(condition_parts) == len(rate_parts):
        return list(zip(condition_parts, rate_parts))
    return [(condition, rate)]


def extract_doc(path: Path) -> list[dict[str, Any]]:
    text = repair_text(path.read_text(encoding="utf-8", errors="replace"))
    rows: list[dict[str, Any]] = []
    heading_stack: list[str] = []
    table_heading = ""
    current_parent = ""

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("#"):
            heading = clean_cell(line.lstrip("#").strip())
            level = len(line) - len(line.lstrip("#"))
            heading_stack = heading_stack[: max(level - 1, 0)]
            heading_stack.append(heading)
            table_heading = " > ".join(heading_stack)
            current_parent = ""
            continue

        bold_heading = re.fullmatch(r"\*\*(.+?)\*\*", line)
        if bold_heading and "|" not in line:
            current_parent = clean_cell(bold_heading.group(1))
            continue

        if not line.startswith("|"):
            continue

        cells = split_markdown_row(line)
        if len(cells) < 2 or is_separator_row(cells) or is_header_row(cells):
            continue

        serial = cells[0] if len(cells) >= 3 else ""
        condition = cells[-2] if len(cells) >= 3 else cells[0]
        rate_text = cells[-1]

        if not has_rate(rate_text):
            if condition:
                current_parent = condition
            continue

        for condition_part, rate_part in split_multiline_rate(condition, rate_text):
            rate_per_aana, rate_parse_note = parse_rate_value(rate_part)
            rows.append(
                {
                    "source_file": str(path),
                    "line_no": line_no,
                    "section_heading": table_heading,
                    "parent_heading": current_parent,
                    "serial_no": serial,
                    "raw_condition": condition_part,
                    "raw_rate_text": rate_part,
                    "rate_per_aana": rate_per_aana,
                    "rate_parse_note": rate_parse_note,
                    "needs_rule_review": "true",
                }
            )

    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract raw valuation rule rows from Markdown valuation documents.")
    parser.add_argument("--docs-dir", default="data/raw/valuation_docs")
    parser.add_argument("--pattern", default="*.md")
    parser.add_argument("--output", default="rules/raw/raw_valuation_rules.csv")
    args = parser.parse_args()

    docs = sorted(Path(args.docs_dir).glob(args.pattern))
    all_rows: list[dict[str, Any]] = []
    for doc in docs:
        all_rows.extend(extract_doc(doc))

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(all_rows)
    df.to_csv(output, index=False, encoding="utf-8-sig")
    print(f"Wrote {len(df):,} raw valuation rule rows from {len(docs):,} documents to {output}")


if __name__ == "__main__":
    main()




