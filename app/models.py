"""Pydantic models for DataLens API requests and responses."""

from typing import Any, Literal
from pydantic import BaseModel, Field


MissingStrategy = Literal[
    "keep",
    "drop_rows",
    "fill_mean",
    "fill_median",
    "fill_mode",
    "fill_zero",
    "fill_value",
]

AnomalyMethod = Literal["iqr", "zscore", "modified_zscore"]
ExportFormat = Literal["csv", "json", "markdown", "html"]
ColumnType = Literal["numeric", "boolean", "datetime", "categorical", "empty"]


class ColumnInfo(BaseModel):
    name: str
    inferred_type: ColumnType
    non_null_count: int
    null_count: int
    null_pct: float
    unique_count: int


class DatasetMeta(BaseModel):
    dataset_id: str
    filename: str
    source_format: str
    row_count: int
    column_count: int
    columns: list[ColumnInfo]
    created_at: str
    updated_at: str
    cleaning_history: list[dict[str, Any]] = Field(default_factory=list)


class DatasetDetailResponse(DatasetMeta):
    preview: list[dict[str, Any]]


class DatasetListResponse(BaseModel):
    total: int
    datasets: list[DatasetMeta]


class CleanRequest(BaseModel):
    drop_duplicates: bool = True
    trim_whitespace: bool = True
    drop_empty_rows: bool = True
    missing_strategy: MissingStrategy = "keep"
    fill_value: str | None = None
    columns_to_drop: list[str] = Field(default_factory=list)
    save_as_new: bool = False


class CleanReport(BaseModel):
    dataset_id: str
    source_dataset_id: str
    saved_as_new: bool
    rows_before: int
    rows_after: int
    columns_before: int
    columns_after: int
    whitespace_trimmed_cells: int
    empty_rows_removed: int
    duplicates_removed: int
    columns_dropped: list[str]
    missing_values_filled: int
    missing_rows_dropped: int
    dataset: DatasetMeta


class NumericStats(BaseModel):
    count: int
    missing: int
    missing_pct: float
    mean: float | None = None
    median: float | None = None
    std: float | None = None
    min: float | None = None
    q1: float | None = None
    q3: float | None = None
    iqr: float | None = None
    p95: float | None = None
    max: float | None = None
    sum: float | None = None
    zeros: int = 0
    negatives: int = 0
    skewness: float | None = None


class ValueFrequency(BaseModel):
    value: str
    count: int
    pct: float


class CategoricalStats(BaseModel):
    count: int
    missing: int
    missing_pct: float
    unique: int
    avg_length: float | None = None
    top_values: list[ValueFrequency] = Field(default_factory=list)


class ColumnSummary(BaseModel):
    name: str
    inferred_type: ColumnType
    numeric: NumericStats | None = None
    categorical: CategoricalStats | None = None


class CorrelationMatrix(BaseModel):
    columns: list[str]
    matrix: list[list[float | None]]


class SummaryResponse(BaseModel):
    dataset_id: str
    filename: str
    row_count: int
    column_count: int
    duplicate_rows: int
    total_cells: int
    missing_cells: int
    missing_pct: float
    columns: list[ColumnSummary]
    correlations: CorrelationMatrix | None = None


class AnomalyRequest(BaseModel):
    method: AnomalyMethod = "iqr"
    threshold: float | None = Field(default=None, gt=0)
    columns: list[str] | None = None


class ColumnAnomalySummary(BaseModel):
    column: str
    method: AnomalyMethod
    threshold: float
    lower_bound: float | None = None
    upper_bound: float | None = None
    anomaly_count: int
    anomaly_pct: float


class AnomalyRecord(BaseModel):
    row_index: int
    column: str
    value: float
    score: float
    reason: str
    row: dict[str, Any]


class AnomalyResponse(BaseModel):
    dataset_id: str
    method: AnomalyMethod
    threshold: float
    total_rows: int
    total_anomalies: int
    anomalous_row_count: int
    truncated: bool = False
    column_summaries: list[ColumnAnomalySummary]
    anomalies: list[AnomalyRecord]


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    datasets_count: int
