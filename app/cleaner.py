"""Automatic data cleaning engine."""

from __future__ import annotations

import statistics
from collections import Counter
from typing import Any

from app.models import CleanRequest
from app.parser import infer_column_type, is_missing, to_float


def _format_number(val: float) -> str:
    if float(val).is_integer():
        return str(int(val))
    return f"{val:.4f}".rstrip("0").rstrip(".")


def clean_dataset(
    headers: list[str],
    rows: list[dict[str, str]],
    options: CleanRequest,
) -> tuple[list[str], list[dict[str, str]], dict[str, Any]]:
    """Apply cleaning pipeline and return (new_headers, new_rows, metrics)."""
    rows_before = len(rows)
    columns_before = len(headers)

    # 1. Drop requested columns
    drop_set = set(options.columns_to_drop)
    columns_dropped = [h for h in headers if h in drop_set]
    new_headers = [h for h in headers if h not in drop_set]

    working_rows: list[dict[str, str]] = [
        {h: str(r.get(h, "")) for h in new_headers} for r in rows
    ]

    # 2. Trim whitespace
    whitespace_trimmed_cells = 0
    if options.trim_whitespace:
        for row in working_rows:
            for col in new_headers:
                orig = row[col]
                trimmed = orig.strip()
                if trimmed != orig:
                    row[col] = trimmed
                    whitespace_trimmed_cells += 1

    # 3. Drop completely empty rows
    empty_rows_removed = 0
    if options.drop_empty_rows:
        kept = []
        for row in working_rows:
            if all(is_missing(row[col]) for col in new_headers):
                empty_rows_removed += 1
            else:
                kept.append(row)
        working_rows = kept

    # 4. Drop duplicate rows
    duplicates_removed = 0
    if options.drop_duplicates:
        seen: set[tuple[str, ...]] = set()
        deduped = []
        for row in working_rows:
            key = tuple(row[col] for col in new_headers)
            if key in seen:
                duplicates_removed += 1
            else:
                seen.add(key)
                deduped.append(row)
        working_rows = deduped

    # 5. Handle missing values
    missing_values_filled = 0
    missing_rows_dropped = 0
    strategy = options.missing_strategy

    if strategy == "drop_rows":
        kept = []
        for row in working_rows:
            if any(is_missing(row[col]) for col in new_headers):
                missing_rows_dropped += 1
            else:
                kept.append(row)
        working_rows = kept
    elif strategy != "keep":
        fill_map: dict[str, str] = {}
        for col in new_headers:
            col_vals = [row[col] for row in working_rows]
            col_type = infer_column_type(col_vals)

            if strategy == "fill_value":
                fill_map[col] = "" if options.fill_value is None else options.fill_value
            elif strategy == "fill_zero":
                fill_map[col] = "0" if col_type == "numeric" else "unknown"
            elif strategy in ("fill_mean", "fill_median"):
                nums = [v for v in (to_float(x) for x in col_vals) if v is not None]
                if col_type == "numeric" and nums:
                    agg = statistics.fmean(nums) if strategy == "fill_mean" else statistics.median(nums)
                    fill_map[col] = _format_number(agg)
                else:
                    non_null = [x.strip() for x in col_vals if not is_missing(x)]
                    fill_map[col] = Counter(non_null).most_common(1)[0][0] if non_null else ""
            elif strategy == "fill_mode":
                non_null = [x.strip() for x in col_vals if not is_missing(x)]
                fill_map[col] = Counter(non_null).most_common(1)[0][0] if non_null else ""

        for row in working_rows:
            for col in new_headers:
                if is_missing(row[col]) and col in fill_map:
                    replacement = fill_map[col]
                    if replacement != row[col]:
                        row[col] = replacement
                        missing_values_filled += 1

    metrics: dict[str, Any] = {
        "rows_before": rows_before,
        "rows_after": len(working_rows),
        "columns_before": columns_before,
        "columns_after": len(new_headers),
        "whitespace_trimmed_cells": whitespace_trimmed_cells,
        "empty_rows_removed": empty_rows_removed,
        "duplicates_removed": duplicates_removed,
        "columns_dropped": columns_dropped,
        "missing_values_filled": missing_values_filled,
        "missing_rows_dropped": missing_rows_dropped,
        "options": options.model_dump(),
    }
    return new_headers, working_rows, metrics
