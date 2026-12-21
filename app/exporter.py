"""Exporters for cleaned CSV, JSON, Markdown, and standalone HTML reports."""

from __future__ import annotations

import csv
import html
import io
import json
from typing import Any

from app.models import AnomalyResponse, SummaryResponse


def export_csv(headers: list[str], rows: list[dict[str, str]]) -> str:
    """Serialize dataset rows back to UTF-8 CSV."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def export_json(
    summary: SummaryResponse,
    anomalies: AnomalyResponse | None = None,
) -> str:
    """Serialize analysis report to formatted JSON."""
    payload: dict[str, Any] = {
        "summary": summary.model_dump(),
    }
    if anomalies is not None:
        payload["anomalies"] = anomalies.model_dump()
    return json.dumps(payload, indent=2, ensure_ascii=False)


def export_markdown(
    summary: SummaryResponse,
    anomalies: AnomalyResponse | None = None,
) -> str:
    """Render analysis report as Markdown."""
    lines: list[str] = [
        f"# DataLens Analysis Report: `{summary.filename}`",
        "",
        "## Overview",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Dataset ID | `{summary.dataset_id}` |",
        f"| Rows | {summary.row_count} |",
        f"| Columns | {summary.column_count} |",
        f"| Duplicate Rows | {summary.duplicate_rows} |",
        f"| Missing Cells | {summary.missing_cells} ({summary.missing_pct}%) |",
        "",
        "## Column Statistics",
        "",
    ]

    for col in summary.columns:
        lines.append(f"### `{col.name}` ({col.inferred_type})")
        lines.append("")
        if col.numeric:
            n = col.numeric
            lines.extend(
                [
                    "| Metric | Value |",
                    "| --- | --- |",
                    f"| Count / Missing | {n.count} / {n.missing} ({n.missing_pct}%) |",
                    f"| Mean / Median | {n.mean} / {n.median} |",
                    f"| Std | {n.std} |",
                    f"| Min / Q1 / Q3 / Max | {n.min} / {n.q1} / {n.q3} / {n.max} |",
                    f"| P95 / Sum | {n.p95} / {n.sum} |",
                    "",
                ]
            )
        elif col.categorical:
            c = col.categorical
            lines.extend(
                [
                    f"- Count / Missing: {c.count} / {c.missing} ({c.missing_pct}%)",
                    f"- Unique Values: {c.unique}",
                    f"- Average Length: {c.avg_length}",
                ]
            )
            if c.top_values:
                lines.append("- Top Values: " + ", ".join(f"`{v.value}` ({v.count})" for v in c.top_values))
            lines.append("")

    if anomalies is not None:
        lines.extend(
            [
                f"## Anomaly Detection (`{anomalies.method}`, threshold={anomalies.threshold})",
                "",
                f"- Total Anomalies: **{anomalies.total_anomalies}** across **{anomalies.anomalous_row_count}** rows",
                "",
                "| Column | Lower Bound | Upper Bound | Anomalies | % |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for s in anomalies.column_summaries:
            lines.append(
                f"| `{s.column}` | {s.lower_bound} | {s.upper_bound} | {s.anomaly_count} | {s.anomaly_pct}% |"
            )
        lines.append("")
        if anomalies.anomalies:
            lines.extend(
                [
                    "### Sample Anomalies",
                    "",
                    "| Row Index | Column | Value | Score | Reason |",
                    "| --- | --- | --- | --- | --- |",
                ]
            )
            for rec in anomalies.anomalies[:20]:
                lines.append(
                    f"| {rec.row_index} | `{rec.column}` | {rec.value} | {rec.score} | {rec.reason} |"
                )
            lines.append("")

    return "\n".join(lines)


def export_html(
    summary: SummaryResponse,
    anomalies: AnomalyResponse | None = None,
) -> str:
    """Render a self-contained HTML report."""
    esc = html.escape
    col_rows = []
    for col in summary.columns:
        if col.numeric:
            n = col.numeric
            detail = (
                f"mean={n.mean}, median={n.median}, std={n.std}, "
                f"min={n.min}, max={n.max}, missing={n.missing_pct}%"
            )
        elif col.categorical:
            c = col.categorical
            tops = ", ".join(f"{esc(v.value)} ({v.count})" for v in c.top_values[:3])
            detail = f"unique={c.unique}, missing={c.missing_pct}%, top=[{tops}]"
        else:
            detail = "empty"
        col_rows.append(
            f"<tr><td><code>{esc(col.name)}</code></td>"
            f"<td><span class='badge'>{esc(col.inferred_type)}</span></td>"
            f"<td>{detail}</td></tr>"
        )

    anomaly_section = ""
    if anomalies is not None:
        a_rows = "".join(
            f"<tr><td>{rec.row_index}</td><td><code>{esc(rec.column)}</code></td>"
            f"<td>{rec.value}</td><td>{rec.score}</td><td>{esc(rec.reason)}</td></tr>"
            for rec in anomalies.anomalies[:20]
        )
        anomaly_section = f"""
        <section>
          <h2>Anomaly Detection ({esc(anomalies.method)}, threshold={anomalies.threshold})</h2>
          <p>Found <strong>{anomalies.total_anomalies}</strong> anomalies across
          <strong>{anomalies.anomalous_row_count}</strong> rows.</p>
          <table>
            <thead><tr><th>Row</th><th>Column</th><th>Value</th><th>Score</th><th>Reason</th></tr></thead>
            <tbody>{a_rows or "<tr><td colspan='5'>No anomalies detected.</td></tr>"}</tbody>
          </table>
        </section>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>DataLens Report - {esc(summary.filename)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 2rem; color: #1f2937; background: #f9fafb; }}
    .container {{ max-width: 980px; margin: 0 auto; background: #fff; padding: 2rem; border-radius: 12px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }}
    h1 {{ margin-top: 0; color: #111827; }}
    h2 {{ margin-top: 2rem; border-bottom: 1px solid #e5e7eb; padding-bottom: 0.4rem; }}
    .cards {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 1rem; margin: 1.5rem 0; }}
    .card {{ background: #f3f4f6; padding: 1rem; border-radius: 8px; }}
    .card .label {{ font-size: 0.85rem; color: #6b7280; }}
    .card .value {{ font-size: 1.5rem; font-weight: 700; margin-top: 0.25rem; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 1rem; font-size: 0.92rem; }}
    th, td {{ border-bottom: 1px solid #e5e7eb; padding: 0.6rem 0.75rem; text-align: left; }}
    th {{ background: #f9fafb; font-weight: 600; }}
    .badge {{ background: #dbeafe; color: #1d4ed8; padding: 0.15rem 0.5rem; border-radius: 999px; font-size: 0.8rem; }}
    code {{ background: #f3f4f6; padding: 0.1rem 0.35rem; border-radius: 4px; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>DataLens Analysis Report</h1>
    <p>File: <code>{esc(summary.filename)}</code> &middot; Dataset ID: <code>{esc(summary.dataset_id)}</code></p>
    <div class="cards">
      <div class="card"><div class="label">Rows</div><div class="value">{summary.row_count}</div></div>
      <div class="card"><div class="label">Columns</div><div class="value">{summary.column_count}</div></div>
      <div class="card"><div class="label">Duplicates</div><div class="value">{summary.duplicate_rows}</div></div>
      <div class="card"><div class="label">Missing %</div><div class="value">{summary.missing_pct}%</div></div>
    </div>
    <section>
      <h2>Column Statistics</h2>
      <table>
        <thead><tr><th>Column</th><th>Type</th><th>Summary</th></tr></thead>
        <tbody>{"".join(col_rows)}</tbody>
      </table>
    </section>
    {anomaly_section}
  </div>
</body>
</html>
"""
