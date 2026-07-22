from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd


def norm(value: Any) -> str:
    return "" if pd.isna(value) else str(value).strip().lower()


def wildcard_match(rule_value: Any, fact_value: Any) -> bool:
    rule = norm(rule_value)
    fact = norm(fact_value)
    return rule in {"", "*", "any", "nan"} or rule == fact


def contains_match(rule_value: Any, fact_value: Any) -> bool:
    rule = norm(rule_value)
    fact = norm(fact_value)
    return rule in {"", "*", "any", "nan"} or rule in fact or fact in rule


def width_matches(rule: pd.Series, width_value: Any) -> bool:
    op = norm(rule.get("width_operator"))
    threshold_raw = rule.get("width_m")
    if op in {"", "*", "any", "nan"} or pd.isna(threshold_raw):
        return True
    try:
        width = float(width_value)
        threshold = float(threshold_raw)
    except (TypeError, ValueError):
        return False
    if op in {">", "gt"}:
        return width > threshold
    if op in {">=", "gte"}:
        return width >= threshold
    if op in {"<", "lt"}:
        return width < threshold
    if op in {"<=", "lte"}:
        return width <= threshold
    if op in {"=", "==", "eq"}:
        return abs(width - threshold) < 0.001
    return False


def rule_matches(rule: pd.Series, fact: pd.Series) -> bool:
    checks = [
        wildcard_match(rule.get("municipality"), fact.get("municipality")),
        wildcard_match(rule.get("ward"), fact.get("ward")),
        wildcard_match(rule.get("touches_road"), fact.get("touches_road")),
        wildcard_match(rule.get("road_type"), fact.get("connected_road_type")),
        contains_match(rule.get("road_name_contains"), fact.get("connected_road_name")),
        contains_match(rule.get("area_name_contains"), fact.get("nearest_chowk_area_name")),
        width_matches(rule, fact.get("connected_road_width_m")),
    ]
    return all(checks)


def best_rule(fact: pd.Series, rules: pd.DataFrame) -> pd.Series | None:
    matches = rules[rules.apply(lambda rule: rule_matches(rule, fact), axis=1)].copy()
    if matches.empty:
        return None
    matches["priority"] = pd.to_numeric(matches.get("priority", 0), errors="coerce").fillna(0)
    matches["rate_per_aana"] = pd.to_numeric(matches["rate_per_aana"], errors="coerce")
    matches = matches.sort_values(["priority", "rate_per_aana"], ascending=[False, False])
    return matches.iloc[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="Match extracted parcel facts to a valuation rule table.")
    parser.add_argument("--facts", default="outputs/facts/parcel_facts.csv")
    parser.add_argument("--rules", default="rules/normalized/valuation_rules.csv")
    parser.add_argument("--output", default="outputs/values/parcel_values.csv")
    parser.add_argument("--xlsx", default="outputs/values/parcel_values.xlsx")
    args = parser.parse_args()

    facts = pd.read_csv(args.facts)
    rules = pd.read_csv(args.rules)

    rows: list[dict[str, Any]] = []
    for _, fact in facts.iterrows():
        rule = best_rule(fact, rules)
        row = fact.to_dict()
        if rule is None:
            row.update(
                {
                    "matched": "false",
                    "rate_per_aana": "",
                    "total_minimum_value": "",
                    "matched_rule_id": "",
                    "matched_rule_condition": "",
                    "valuation_review_reason": "no_rule_match",
                }
            )
        else:
            rate = float(rule["rate_per_aana"])
            area = float(fact["area_aana"])
            row.update(
                {
                    "matched": "true",
                    "rate_per_aana": rate,
                    "total_minimum_value": round(rate * area, 2),
                    "matched_rule_id": rule.get("rule_id", ""),
                    "matched_rule_condition": rule.get("raw_condition", ""),
                    "valuation_review_reason": "",
                }
            )
        rows.append(row)

    output_df = pd.DataFrame(rows)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output_df.to_csv(output, index=False, encoding="utf-8-sig")
    if args.xlsx:
        xlsx = Path(args.xlsx)
        xlsx.parent.mkdir(parents=True, exist_ok=True)
        output_df.to_excel(xlsx, index=False)
    print(f"Wrote {len(output_df):,} parcel value rows to {output}")


if __name__ == "__main__":
    main()


