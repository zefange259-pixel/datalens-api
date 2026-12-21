"""Statistical summary and correlation analysis."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime

import numpy as np

from app.models import (
    AggFunc,
    CategoricalStats,
    ColumnSummary,
    CorrelationMatrix,
    GroupByBucket,
    GroupByRequest,
    GroupByResponse,
    NumericStats,
    SummaryResponse,
    TimeGranularity,
    TimeseriesPoint,
    TimeseriesRequest,
    TimeseriesResponse,
    ValueFrequency,
)
from app.parser import infer_column_type, is_missing, to_float


def _safe_round(val: float | None, digits: int = 4) -> float | None:
    if val is None or not math.isfinite(val):
        return None
    return round(float(val), digits)


def _compute_numeric_stats(values: list[str], total_rows: int) -> NumericStats:
    nums = [v for v in (to_float(x) for x in values) if v is not None]
    count = len(nums)
    missing = total_rows - count
    missing_pct = round((missing / total_rows) * 100, 2) if total_rows > 0 else 0.0

    if count == 0:
        return NumericStats(count=0, missing=missing, missing_pct=missing_pct)

    arr = np.array(nums, dtype=float)
    q1 = float(np.percentile(arr, 25))
    median = float(np.percentile(arr, 50))
    q3 = float(np.percentile(arr, 75))
    p95 = float(np.percentile(arr, 95))
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=1)) if count > 1 else 0.0

    skewness: float | None = None
    if count > 2 and std > 0:
        skewness = float(np.mean(((arr - mean) / std) ** 3))

    return NumericStats(
        count=count,
        missing=missing,
        missing_pct=missing_pct,
        mean=_safe_round(mean),
        median=_safe_round(median),
        std=_safe_round(std),
        min=_safe_round(float(np.min(arr))),
        q1=_safe_round(q1),
        q3=_safe_round(q3),
        iqr=_safe_round(q3 - q1),
        p95=_safe_round(p95),
        max=_safe_round(float(np.max(arr))),
        sum=_safe_round(float(np.sum(arr))),
        zeros=int(np.sum(arr == 0)),
        negatives=int(np.sum(arr < 0)),
        skewness=_safe_round(skewness),
    )


def _compute_categorical_stats(values: list[str], total_rows: int, top_k: int = 5) -> CategoricalStats:
    non_null = [v.strip() for v in values if not is_missing(v)]
    count = len(non_null)
    missing = total_rows - count
    missing_pct = round((missing / total_rows) * 100, 2) if total_rows > 0 else 0.0

    if count == 0:
        return CategoricalStats(count=0, missing=missing, missing_pct=missing_pct, unique=0)

    counter = Counter(non_null)
    top_values = [
        ValueFrequency(value=k, count=c, pct=round((c / count) * 100, 2))
        for k, c in counter.most_common(top_k)
    ]
    avg_len = sum(len(v) for v in non_null) / count
    return CategoricalStats(
        count=count,
        missing=missing,
        missing_pct=missing_pct,
        unique=len(counter),
        avg_length=round(avg_len, 2),
        top_values=top_values,
    )


def _compute_correlations(
    numeric_cols: list[str],
    rows: list[dict[str, str]],
) -> CorrelationMatrix | None:
    if len(numeric_cols) < 2:
        return None

    matrix: list[list[float | None]] = []
    parsed: dict[str, list[float | None]] = {
        col: [to_float(r.get(col, "")) for r in rows] for col in numeric_cols
    }

    for c1 in numeric_cols:
        row_corr: list[float | None] = []
        v1 = parsed[c1]
        for c2 in numeric_cols:
            if c1 == c2:
                row_corr.append(1.0)
                continue
            v2 = parsed[c2]
            pairs = [(a, b) for a, b in zip(v1, v2) if a is not None and b is not None]
            if len(pairs) < 2:
                row_corr.append(None)
                continue
            a_arr = np.array([p[0] for p in pairs], dtype=float)
            b_arr = np.array([p[1] for p in pairs], dtype=float)
            if np.std(a_arr) == 0 or np.std(b_arr) == 0:
                row_corr.append(None)
                continue
            corr = float(np.corrcoef(a_arr, b_arr)[0, 1])
            row_corr.append(_safe_round(corr))
        matrix.append(row_corr)

    return CorrelationMatrix(columns=numeric_cols, matrix=matrix)


def summarize_dataset(
    dataset_id: str,
    filename: str,
    headers: list[str],
    rows: list[dict[str, str]],
) -> SummaryResponse:
    """Compute a complete statistical profile for a dataset."""
    total_rows = len(rows)
    total_cols = len(headers)
    total_cells = total_rows * total_cols

    seen: set[tuple[str, ...]] = set()
    duplicate_rows = 0
    missing_cells = 0
    for row in rows:
        key = tuple(row.get(col, "").strip() for col in headers)
        if key in seen:
            duplicate_rows += 1
        else:
            seen.add(key)
        for col in headers:
            if is_missing(row.get(col, "")):
                missing_cells += 1

    missing_pct = round((missing_cells / total_cells) * 100, 2) if total_cells > 0 else 0.0

    column_summaries: list[ColumnSummary] = []
    numeric_cols: list[str] = []
    for col in headers:
        values = [r.get(col, "") for r in rows]
        inferred = infer_column_type(values)
        if inferred == "numeric":
            numeric_cols.append(col)
            column_summaries.append(
                ColumnSummary(
                    name=col,
                    inferred_type=inferred,
                    numeric=_compute_numeric_stats(values, total_rows),
                )
            )
        else:
            column_summaries.append(
                ColumnSummary(
                    name=col,
                    inferred_type=inferred,
                    categorical=_compute_categorical_stats(values, total_rows),
                )
            )

    correlations = _compute_correlations(numeric_cols, rows)

    return SummaryResponse(
        dataset_id=dataset_id,
        filename=filename,
        row_count=total_rows,
        column_count=total_cols,
        duplicate_rows=duplicate_rows,
        total_cells=total_cells,
        missing_cells=missing_cells,
        missing_pct=missing_pct,
        columns=column_summaries,
        correlations=correlations,
    )


def _aggregate(values: list[float], agg: AggFunc) -> float:
    if agg == "count":
        return float(len(values))
    if not values:
        return 0.0
    arr = np.array(values, dtype=float)
    if agg == "sum":
        return float(np.sum(arr))
    if agg == "mean":
        return float(np.mean(arr))
    if agg == "median":
        return float(np.median(arr))
    if agg == "min":
        return float(np.min(arr))
    if agg == "max":
        return float(np.max(arr))
    return float(np.sum(arr))


def compute_groupby(
    dataset_id: str,
    headers: list[str],
    rows: list[dict[str, str]],
    request: GroupByRequest,
) -> GroupByResponse:
    """Group rows by a column and aggregate a numeric metric."""
    if request.group_by not in headers:
        raise ValueError(f"Column '{request.group_by}' not found.")
    if request.metric_column not in headers:
        raise ValueError(f"Column '{request.metric_column}' not found.")

    grouped: dict[str, list[float]] = defaultdict(list)
    row_counts: dict[str, int] = defaultdict(int)
    for row in rows:
        raw_key = row.get(request.group_by, "").strip()
        key = "(missing)" if is_missing(raw_key) else raw_key
        row_counts[key] += 1
        val = to_float(row.get(request.metric_column, ""))
        if val is not None:
            grouped[key].append(val)

    raw_buckets: list[tuple[str, float, int]] = []
    for key, cnt in row_counts.items():
        val = _aggregate(grouped.get(key, []), request.agg)
        raw_buckets.append((key, round(val, 4), cnt))

    raw_buckets.sort(key=lambda b: b[1], reverse=True)
    total_val = sum(b[1] for b in raw_buckets) if request.agg in ("sum", "count") else 0.0
    limited = raw_buckets[: request.limit]

    buckets = [
        GroupByBucket(
            group=k,
            value=v,
            row_count=cnt,
            pct_of_total=round((v / total_val) * 100, 2) if total_val else 0.0,
        )
        for k, v, cnt in limited
    ]
    return GroupByResponse(
        dataset_id=dataset_id,
        group_by=request.group_by,
        metric_column=request.metric_column,
        agg=request.agg,
        total_groups=len(raw_buckets),
        buckets=buckets,
    )


def _parse_date(text: str) -> datetime | None:
    cleaned = text.strip().replace("Z", "")
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M",
        "%d-%m-%Y",
        "%m/%d/%Y",
    ):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def _bucket_date(dt: datetime, granularity: TimeGranularity) -> str:
    if granularity == "month":
        return dt.strftime("%Y-%m")
    if granularity == "week":
        iso = dt.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    return dt.strftime("%Y-%m-%d")


def compute_timeseries(
    dataset_id: str,
    headers: list[str],
    rows: list[dict[str, str]],
    request: TimeseriesRequest,
) -> TimeseriesResponse:
    """Aggregate a numeric metric over a datetime column."""
    if request.date_column not in headers:
        raise ValueError(f"Column '{request.date_column}' not found.")
    if request.metric_column not in headers:
        raise ValueError(f"Column '{request.metric_column}' not found.")

    buckets: dict[str, list[float]] = defaultdict(list)
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        dt = _parse_date(row.get(request.date_column, ""))
        if dt is None:
            continue
        period = _bucket_date(dt, request.granularity)
        counts[period] += 1
        val = to_float(row.get(request.metric_column, ""))
        if val is not None:
            buckets[period].append(val)

    points = [
        TimeseriesPoint(
            period=period,
            value=round(_aggregate(buckets.get(period, []), request.agg), 4),
            row_count=counts[period],
        )
        for period in sorted(counts.keys())
    ]
    return TimeseriesResponse(
        dataset_id=dataset_id,
        date_column=request.date_column,
        metric_column=request.metric_column,
        agg=request.agg,
        granularity=request.granularity,
        points=points,
    )
