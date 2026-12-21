"""FastAPI entrypoint for DataLens API."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.analyzer import summarize_dataset
from app.anomaly import detect_anomalies
from app.cleaner import clean_dataset
from app.config import settings
from app.exporter import export_csv, export_html, export_json, export_markdown
from app.models import (
    AnomalyMethod,
    AnomalyRequest,
    AnomalyResponse,
    CleanReport,
    CleanRequest,
    DatasetDetailResponse,
    DatasetListResponse,
    DatasetMeta,
    ExportFormat,
    HealthResponse,
    SummaryResponse,
)
from app.parser import ParseError, parse_file
from app.storage import DatasetNotFoundError, store

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "A lightweight FastAPI service for uploading CSV/TSV/XLSX datasets, "
        "automatic cleaning, statistical profiling, anomaly detection, and "
        "multi-format report export."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _safe_filename(name: str) -> str:
    return Path(name).name.replace('"', "").replace("\r", "").replace("\n", "") or "dataset"


@app.get("/", include_in_schema=False)
def root() -> FileResponse:
    """Serve the DataLens Studio web dashboard."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/v1/info", tags=["General"])
def info() -> dict[str, str]:
    """Service overview and documentation links."""
    return {
        "service": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
        "health": "/api/v1/health",
    }


@app.get("/api/v1/health", response_model=HealthResponse, tags=["General"])
def health() -> HealthResponse:
    """Health check endpoint."""
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        datasets_count=store.count(),
    )


@app.post("/api/v1/datasets/upload", response_model=DatasetMeta, status_code=201, tags=["Datasets"])
async def upload_dataset(
    file: Annotated[UploadFile, File(description="CSV, TSV, or XLSX file")],
    sheet: Annotated[str | None, Query(description="Optional sheet name for .xlsx files")] = None,
) -> DatasetMeta:
    """Upload a CSV, TSV, or XLSX dataset and infer its schema."""
    filename = _safe_filename(file.filename or "upload.csv")
    content = await file.read()

    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds maximum allowed size ({settings.max_upload_bytes // (1024 * 1024)} MB).",
        )

    try:
        source_format, headers, rows = parse_file(filename, content, sheet_name=sheet)
    except ParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return store.create(
        filename=filename,
        source_format=source_format,
        headers=headers,
        rows=rows,
    )


@app.post("/api/v1/datasets/load-sample", response_model=DatasetMeta, status_code=201, tags=["Datasets"])
def load_sample_dataset() -> DatasetMeta:
    """Load the built-in sales sample dataset for instant exploration."""
    sample_path = settings.samples_dir / "sales_sample.csv"
    if not sample_path.exists():
        raise HTTPException(status_code=404, detail="Sample dataset file not found.")
    source_format, headers, rows = parse_file(sample_path.name, sample_path.read_bytes())
    return store.create(
        filename=sample_path.name,
        source_format=source_format,
        headers=headers,
        rows=rows,
    )


@app.get("/api/v1/datasets", response_model=DatasetListResponse, tags=["Datasets"])
def list_datasets() -> DatasetListResponse:
    """List all stored datasets."""
    items = store.list_all()
    return DatasetListResponse(total=len(items), datasets=items)


@app.get("/api/v1/datasets/{dataset_id}", response_model=DatasetDetailResponse, tags=["Datasets"])
def get_dataset(
    dataset_id: str,
    limit: Annotated[int, Query(ge=0, le=200, description="Number of preview rows")] = settings.preview_default_rows,
) -> DatasetDetailResponse:
    """Fetch dataset metadata and preview rows."""
    try:
        meta, _, rows = store.load(dataset_id)
    except DatasetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return DatasetDetailResponse(
        **meta.model_dump(),
        preview=rows[:limit],
    )


@app.delete("/api/v1/datasets/{dataset_id}", status_code=204, tags=["Datasets"])
def delete_dataset(dataset_id: str) -> Response:
    """Delete a dataset by ID."""
    try:
        store.delete(dataset_id)
    except DatasetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=204)


@app.post("/api/v1/datasets/{dataset_id}/clean", response_model=CleanReport, tags=["Analysis"])
def clean_dataset_endpoint(dataset_id: str, request: CleanRequest) -> CleanReport:
    """Clean a dataset (whitespace, empty rows, duplicates, missing values, column drop)."""
    try:
        meta, headers, rows = store.load(dataset_id)
    except DatasetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    new_headers, new_rows, metrics = clean_dataset(headers, rows, request)

    if request.save_as_new:
        stem = Path(meta.filename).stem
        new_meta = store.create(
            filename=f"{stem}_cleaned.csv",
            source_format="csv",
            headers=new_headers,
            rows=new_rows,
            cleaning_history=[*meta.cleaning_history, metrics],
        )
        target_id = new_meta.dataset_id
    else:
        new_meta = store.update(
            dataset_id=dataset_id,
            headers=new_headers,
            rows=new_rows,
            history_entry=metrics,
        )
        target_id = dataset_id

    return CleanReport(
        dataset_id=target_id,
        source_dataset_id=dataset_id,
        saved_as_new=request.save_as_new,
        rows_before=metrics["rows_before"],
        rows_after=metrics["rows_after"],
        columns_before=metrics["columns_before"],
        columns_after=metrics["columns_after"],
        whitespace_trimmed_cells=metrics["whitespace_trimmed_cells"],
        empty_rows_removed=metrics["empty_rows_removed"],
        duplicates_removed=metrics["duplicates_removed"],
        columns_dropped=metrics["columns_dropped"],
        missing_values_filled=metrics["missing_values_filled"],
        missing_rows_dropped=metrics["missing_rows_dropped"],
        dataset=new_meta,
    )


@app.get("/api/v1/datasets/{dataset_id}/summary", response_model=SummaryResponse, tags=["Analysis"])
def dataset_summary(dataset_id: str) -> SummaryResponse:
    """Generate statistical summary and Pearson correlation matrix."""
    try:
        meta, headers, rows = store.load(dataset_id)
    except DatasetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return summarize_dataset(dataset_id, meta.filename, headers, rows)


@app.post("/api/v1/datasets/{dataset_id}/anomalies", response_model=AnomalyResponse, tags=["Analysis"])
def dataset_anomalies(dataset_id: str, request: AnomalyRequest) -> AnomalyResponse:
    """Detect numeric anomalies using IQR, Z-score, or Modified Z-score."""
    try:
        _, headers, rows = store.load(dataset_id)
    except DatasetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return detect_anomalies(dataset_id, headers, rows, request)


@app.get("/api/v1/datasets/{dataset_id}/export", tags=["Export"])
def export_dataset_report(
    dataset_id: str,
    format: Annotated[ExportFormat, Query(description="Export format")] = "json",
    include_anomalies: Annotated[bool, Query(description="Include anomaly detection in report exports")] = True,
    anomaly_method: Annotated[AnomalyMethod, Query(description="Anomaly detection method for reports")] = "iqr",
) -> Response:
    """Export cleaned CSV data or a JSON / Markdown / HTML analysis report."""
    try:
        meta, headers, rows = store.load(dataset_id)
    except DatasetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    stem = Path(meta.filename).stem
    if format == "csv":
        content = export_csv(headers, rows)
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{stem}.csv"'},
        )

    summary = summarize_dataset(dataset_id, meta.filename, headers, rows)
    anomalies = (
        detect_anomalies(dataset_id, headers, rows, AnomalyRequest(method=anomaly_method))
        if include_anomalies
        else None
    )

    if format == "json":
        content = export_json(summary, anomalies)
        return Response(
            content=content,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{stem}_report.json"'},
        )
    if format == "markdown":
        content = export_markdown(summary, anomalies)
        return Response(
            content=content,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{stem}_report.md"'},
        )

    content = export_html(summary, anomalies)
    return Response(
        content=content,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{stem}_report.html"'},
    )
