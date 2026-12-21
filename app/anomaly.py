"""Numeric anomaly detection using IQR, Z-score, and Modified Z-score (MAD)."""

from __future__ import annotations

import numpy as np

from app.config import settings
from app.models import (
    AnomalyMethod,
    AnomalyRecord,
    AnomalyRequest,
    AnomalyResponse,
    ColumnAnomalySummary,
)
from app.parser import infer_column_type, to_float

DEFAULT_THRESHOLDS: dict[AnomalyMethod, float] = {
    "iqr": 1.5,
    "zscore": 3.0,
    "modified_zscore": 3.5,
}


def detect_anomalies(
    dataset_id: str,
    headers: list[str],
    rows: list[dict[str, str]],
    request: AnomalyRequest,
) -> AnomalyResponse:
    """Detect anomalies across requested (or all numeric) columns."""
    method = request.method
    threshold = request.threshold if request.threshold is not None else DEFAULT_THRESHOLDS[method]

    if request.columns:
        target_cols = [c for c in request.columns if c in headers]
    else:
        target_cols = [
            c for c in headers if infer_column_type([r.get(c, "") for r in rows]) == "numeric"
        ]

    column_summaries: list[ColumnAnomalySummary] = []
    all_records: list[AnomalyRecord] = []
    anomalous_rows: set[int] = set()

    for col in target_cols:
        indexed_vals: list[tuple[int, float]] = []
        for idx, row in enumerate(rows):
            val = to_float(row.get(col, ""))
            if val is not None:
                indexed_vals.append((idx, val))

        if len(indexed_vals) < 3:
            column_summaries.append(
                ColumnAnomalySummary(
                    column=col,
                    method=method,
                    threshold=threshold,
                    anomaly_count=0,
                    anomaly_pct=0.0,
                )
            )
            continue

        arr = np.array([v for _, v in indexed_vals], dtype=float)
        lower_bound: float | None = None
        upper_bound: float | None = None
        col_count = 0

        if method == "iqr":
            q1 = float(np.percentile(arr, 25))
            q3 = float(np.percentile(arr, 75))
            iqr = q3 - q1
            if iqr > 0:
                lower_bound = round(q1 - threshold * iqr, 4)
                upper_bound = round(q3 + threshold * iqr, 4)
                for row_idx, val in indexed_vals:
                    if val < lower_bound or val > upper_bound:
                        score = (
                            (lower_bound - val) / iqr if val < lower_bound else (val - upper_bound) / iqr
                        )
                        reason = f"Below IQR lower bound ({lower_bound})" if val < lower_bound else f"Above IQR upper bound ({upper_bound})"
                        col_count += 1
                        anomalous_rows.add(row_idx)
                        all_records.append(
                            AnomalyRecord(
                                row_index=row_idx,
                                column=col,
                                value=val,
                                score=round(float(score), 4),
                                reason=reason,
                                row=rows[row_idx],
                            )
                        )
        elif method == "zscore":
            mean = float(np.mean(arr))
            std = float(np.std(arr, ddof=1))
            if std > 0:
                lower_bound = round(mean - threshold * std, 4)
                upper_bound = round(mean + threshold * std, 4)
                for row_idx, val in indexed_vals:
                    z = abs(val - mean) / std
                    if z > threshold:
                        col_count += 1
                        anomalous_rows.add(row_idx)
                        all_records.append(
                            AnomalyRecord(
                                row_index=row_idx,
                                column=col,
                                value=val,
                                score=round(float(z), 4),
                                reason=f"|z-score| = {z:.2f} > {threshold}",
                                row=rows[row_idx],
                            )
                        )
        elif method == "modified_zscore":
            median = float(np.median(arr))
            mad = float(np.median(np.abs(arr - median)))
            if mad > 0:
                scale = mad / 0.6745
                lower_bound = round(median - threshold * scale, 4)
                upper_bound = round(median + threshold * scale, 4)
                for row_idx, val in indexed_vals:
                    mz = abs(0.6745 * (val - median) / mad)
                    if mz > threshold:
                        col_count += 1
                        anomalous_rows.add(row_idx)
                        all_records.append(
                            AnomalyRecord(
                                row_index=row_idx,
                                column=col,
                                value=val,
                                score=round(float(mz), 4),
                                reason=f"|modified z-score| = {mz:.2f} > {threshold}",
                                row=rows[row_idx],
                            )
                        )

        pct = round((col_count / len(indexed_vals)) * 100, 2) if indexed_vals else 0.0
        column_summaries.append(
            ColumnAnomalySummary(
                column=col,
                method=method,
                threshold=threshold,
                lower_bound=lower_bound,
                upper_bound=upper_bound,
                anomaly_count=col_count,
                anomaly_pct=pct,
            )
        )

    all_records.sort(key=lambda r: r.score, reverse=True)
    truncated = len(all_records) > settings.max_anomalies_returned
    return AnomalyResponse(
        dataset_id=dataset_id,
        method=method,
        threshold=threshold,
        total_rows=len(rows),
        total_anomalies=len(all_records),
        anomalous_row_count=len(anomalous_rows),
        truncated=truncated,
        column_summaries=column_summaries,
        anomalies=all_records[: settings.max_anomalies_returned],
    )
