"""Automatic data cleaning engine."""

from __future__ import annotations

import statistics
from collections import Counter
from typing import Any

from app.anomaly import DEFAULT_THRESHOLDS
from app.models import CleanRequest, MissingStrategy
from app.parser import infer_column_type, is_missing, to_float
import numpy as np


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

    # 5. Handle missing values (supports per-column strategy overrides)
    missing_values_filled = 0
    missing_rows_dropped = 0
    default_strategy: MissingStrategy = options.missing_strategy
    col_strategies: dict[str, MissingStrategy] = {
        col: options.column_strategies.get(col, default_strategy) for col in new_headers
    }

    drop_cols = {col for col, strat in col_strategies.items() if strat == "drop_rows"}
    if drop_cols:
        kept = []
        for row in working_rows:
            if any(is_missing(row[col]) for col in drop_cols):
                missing_rows_dropped += 1
            else:
                kept.append(row)
        working_rows = kept

    fill_map: dict[str, str] = {}
    for col in new_headers:
        strat = col_strategies[col]
        if strat in ("keep", "drop_rows"):
            continue
        col_vals = [row[col] for row in working_rows]
        col_type = infer_column_type(col_vals)

        if strat == "fill_value":
            fill_map[col] = "" if options.fill_value is None else options.fill_value
        elif strat == "fill_zero":
            fill_map[col] = "0" if col_type == "numeric" else "unknown"
        elif strat in ("fill_mean", "fill_median"):
            nums = [v for v in (to_float(x) for x in col_vals) if v is not None]
            if col_type == "numeric" and nums:
                agg = statistics.fmean(nums) if strat == "fill_mean" else statistics.median(nums)
                fill_map[col] = _format_number(agg)
            else:
                non_null = [x.strip() for x in col_vals if not is_missing(x)]
                fill_map[col] = Counter(non_null).most_common(1)[0][0] if non_null else ""
        elif strat == "fill_mode":
            non_null = [x.strip() for x in col_vals if not is_missing(x)]
            fill_map[col] = Counter(non_null).most_common(1)[0][0] if non_null else ""

    for row in working_rows:
        for col, replacement in fill_map.items():
            if is_missing(row[col]) and replacement != row[col]:
                row[col] = replacement
                missing_values_filled += 1

    # 6. Optional outlier handling (drop rows or clip to bounds)
    outliers_handled = 0
    if options.outlier_action != "none" and len(working_rows) >= 3:
        method = options.outlier_method
        threshold = (
            options.outlier_threshold
            if options.outlier_threshold is not None
            else DEFAULT_THRESHOLDS[method]
        )
        bounds_map: dict[str, tuple[float, float]] = {}
        for col in new_headers:
            col_vals = [row[col] for row in working_rows]
            if infer_column_type(col_vals) != "numeric":
                continue
            nums = [v for v in (to_float(x) for x in col_vals) if v is not None]
            if len(nums) < 3:
                continue
            arr = np.array(nums, dtype=float)
            if method == "iqr":
                q1, q3 = float(np.percentile(arr, 25)), float(np.percentile(arr, 75))
                iqr = q3 - q1
                if iqr > 0:
                    bounds_map[col] = (q1 - threshold * iqr, q3 + threshold * iqr)
            elif method == "zscore":
                mean, std = float(np.mean(arr)), float(np.std(arr, ddof=1))
                if std > 0:
                    bounds_map[col] = (mean - threshold * std, mean + threshold * std)
            elif method == "modified_zscore":
                median = float(np.median(arr))
                mad = float(np.median(np.abs(arr - median)))
                if mad > 0:
                    scale = mad / 0.6745
                    bounds_map[col] = (median - threshold * scale, median + threshold * scale)

        if options.outlier_action == "drop":
            kept = []
            for row in working_rows:
                is_out = False
                for col, (lo, hi) in bounds_map.items():
                    val = to_float(row[col])
                    if val is not None and (val < lo or val > hi):
                        is_out = True
                        break
                if is_out:
                    outliers_handled += 1
                else:
                    kept.append(row)
            working_rows = kept
        elif options.outlier_action == "clip":
            for row in working_rows:
                for col, (lo, hi) in bounds_map.items():
                    val = to_float(row[col])
                    if val is not None:
                        if val < lo:
                            row[col] = _format_number(lo)
                            outliers_handled += 1
                        elif val > hi:
                            row[col] = _format_number(hi)
                            outliers_handled += 1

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
        "outliers_handled": outliers_handled,
        "options": options.model_dump(),
    }
    return new_headers, working_rows, metrics
