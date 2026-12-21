"""Exporters for cleaned CSV, JSON, Markdown, and standalone HTML reports."""

from __future__ import annotations

import csv
import html
import io
import json
from typing import Any

from app.models import AnomalyResponse, CorrelationMatrix, NumericStats, SummaryResponse, ValueFrequency
from app.parser import to_float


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


def _svg_box_plot(n: NumericStats) -> str:
    if n.min is None or n.max is None or n.q1 is None or n.q3 is None or n.median is None or n.min == n.max:
        return ""
    w, h, pad = 340, 50, 18
    span = n.max - n.min

    def x(val: float) -> float:
        return pad + ((val - n.min) / span) * (w - pad * 2)  # type: ignore[operator]

    x_min, x_q1, x_med, x_q3, x_max = x(n.min), x(n.q1), x(n.median), x(n.q3), x(n.max)
    box_w = max(2.0, x_q3 - x_q1)
    return (
        f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" class="chart-svg">'
        f'<line x1="{x_min:.1f}" y1="20" x2="{x_max:.1f}" y2="20" stroke="#94a3b8" stroke-width="2" />'
        f'<line x1="{x_min:.1f}" y1="12" x2="{x_min:.1f}" y2="28" stroke="#64748b" stroke-width="2" />'
        f'<line x1="{x_max:.1f}" y1="12" x2="{x_max:.1f}" y2="28" stroke="#64748b" stroke-width="2" />'
        f'<rect x="{x_q1:.1f}" y="10" width="{box_w:.1f}" height="20" rx="3" fill="#dbeafe" stroke="#2563eb" stroke-width="1.5" />'
        f'<line x1="{x_med:.1f}" y1="10" x2="{x_med:.1f}" y2="30" stroke="#1d4ed8" stroke-width="2.5" />'
        f'<text x="{pad}" y="44" font-size="10" fill="#64748b">{n.min}</text>'
        f'<text x="{w / 2:.1f}" y="44" font-size="10" fill="#1d4ed8" text-anchor="middle">median {n.median}</text>'
        f'<text x="{w - pad}" y="44" font-size="10" fill="#64748b" text-anchor="end">{n.max}</text>'
        "</svg>"
    )


def _svg_bar_chart(top_values: list[ValueFrequency]) -> str:
    if not top_values:
        return ""
    esc = html.escape
    max_count = max((v.count for v in top_values), default=1) or 1
    max_label_len = max((min(len(v.value), 22) for v in top_values), default=6)
    label_w = min(155.0, max(92.0, max_label_len * 7.2 + 10.0))
    row_h, w, count_w = 22, 360, 72
    h = len(top_values) * row_h + 6
    bar_max_w = max(80.0, w - label_w - count_w)

    parts = [f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" class="chart-svg">']
    for i, item in enumerate(top_values):
        y = i * row_h + 4
        bw = max(4.0, (item.count / max_count) * bar_max_w)
        label = item.value if len(item.value) <= 22 else item.value[:21] + "…"
        parts.append(
            f'<text x="0" y="{y + 13}" font-size="11" fill="#334155"><title>{esc(item.value)}</title>{esc(label)}</text>'
            f'<rect x="{label_w:.1f}" y="{y + 2}" width="{bw:.1f}" height="14" rx="3" fill="#6366f1" />'
            f'<text x="{label_w + bw + 6:.1f}" y="{y + 13}" font-size="10" fill="#64748b">{item.count} ({item.pct}%)</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _html_heatmap(corr: CorrelationMatrix | None) -> str:
    if not corr or len(corr.columns) < 2:
        return ""
    esc = html.escape

    def bg_color(val: float | None) -> str:
        if val is None:
            return "#f1f5f9"
        alpha = min(0.92, abs(val) * 0.85 + 0.08)
        return f"rgba(37,99,235,{alpha:.2f})" if val >= 0 else f"rgba(220,38,38,{alpha:.2f})"

    head = "<tr><th></th>" + "".join(f"<th><code>{esc(c)}</code></th>" for c in corr.columns) + "</tr>"
    body_rows = []
    for i, row in enumerate(corr.matrix):
        cells = []
        for v in row:
            txt_color = "#ffffff" if (v is not None and abs(v) > 0.55) else "#0f172a"
            text = "-" if v is None else f"{v:.2f}"
            cells.append(
                f'<td style="background:{bg_color(v)};color:{txt_color};text-align:center;font-weight:600;">{text}</td>'
            )
        body_rows.append(f"<tr><th><code>{esc(corr.columns[i])}</code></th>{''.join(cells)}</tr>")
    return (
        "<section>"
        "<h2>Correlation Matrix (Pearson)</h2>"
        '<p class="muted">Blue = positive correlation &middot; Red = negative correlation</p>'
        f'<div class="table-wrap"><table><thead>{head}</thead><tbody>{"".join(body_rows)}</tbody></table></div>'
        "</section>"
    )


def _svg_anomaly_scatter(
    rows: list[dict[str, str]] | None,
    anomalies: AnomalyResponse,
) -> str:
    if not rows:
        return ""
    target = next((s for s in anomalies.column_summaries if s.anomaly_count > 0), None)
    if target is None and anomalies.column_summaries:
        target = anomalies.column_summaries[0]
    if target is None:
        return ""

    col = target.column
    points: list[tuple[int, float]] = []
    for idx, row in enumerate(rows[:500]):
        val = to_float(row.get(col, ""))
        if val is not None:
            points.append((idx, val))
    if len(points) < 2:
        return ""

    anom_idx = {r.row_index for r in anomalies.anomalies if r.column == col}
    min_v = min(v for _, v in points)
    max_v = max(v for _, v in points)
    span_v = (max_v - min_v) or 1.0
    w, h, pad_l, pad_r, pad_t, pad_b = 760, 220, 60, 20, 18, 28

    def sx(i: int) -> float:
        return pad_l + (i / max(len(points) - 1, 1)) * (w - pad_l - pad_r)

    def sy(v: float) -> float:
        return pad_t + (1.0 - (v - min_v) / span_v) * (h - pad_t - pad_b)

    lines = []
    for bound in (target.lower_bound, target.upper_bound):
        if bound is not None and min_v <= bound <= max_v:
            yy = sy(bound)
            lines.append(
                f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{w - pad_r}" y2="{yy:.1f}" stroke="#f59e0b" stroke-dasharray="4 4" />'
            )

    circles = []
    for i, (row_idx, val) in enumerate(points):
        is_anom = row_idx in anom_idx
        color = "#dc2626" if is_anom else "#2563eb"
        r = 5.5 if is_anom else 3.2
        tag = " (anomaly)" if is_anom else ""
        circles.append(
            f'<circle cx="{sx(i):.1f}" cy="{sy(val):.1f}" r="{r}" fill="{color}" opacity="{0.95 if is_anom else 0.72}">'
            f"<title>Row {row_idx}: {val}{tag}</title></circle>"
        )

    esc = html.escape
    return (
        f"<h3>Distribution &amp; Outliers: <code>{esc(col)}</code></h3>"
        f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" class="chart-svg">'
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{h - pad_b}" stroke="#cbd5e1" />'
        f'<line x1="{pad_l}" y1="{h - pad_b}" x2="{w - pad_r}" y2="{h - pad_b}" stroke="#cbd5e1" />'
        f'{"".join(lines)}{"".join(circles)}'
        f'<text x="{pad_l - 8}" y="{pad_t + 4}" font-size="10" fill="#64748b" text-anchor="end">{max_v:.1f}</text>'
        f'<text x="{pad_l - 8}" y="{h - pad_b + 4}" font-size="10" fill="#64748b" text-anchor="end">{min_v:.1f}</text>'
        f'<text x="{w / 2:.1f}" y="{h - 6}" font-size="10" fill="#64748b" text-anchor="middle">Sample index (first {len(points)} numeric rows)</text>'
        "</svg>"
    )


def export_html(
    summary: SummaryResponse,
    anomalies: AnomalyResponse | None = None,
    rows: list[dict[str, str]] | None = None,
) -> str:
    """Render a self-contained HTML report with embedded SVG charts."""
    esc = html.escape
    stat_cards = []
    for col in summary.columns:
        if col.numeric:
            n = col.numeric
            stat_cards.append(
                f"""
                <div class="stat-card">
                  <div class="stat-head"><strong><code>{esc(col.name)}</code></strong><span class="badge">numeric</span></div>
                  <div class="kv">
                    <div><span>Mean</span><strong>{n.mean}</strong></div>
                    <div><span>Median</span><strong>{n.median}</strong></div>
                    <div><span>Std</span><strong>{n.std}</strong></div>
                    <div><span>Q1 / Q3</span><strong>{n.q1} / {n.q3}</strong></div>
                    <div><span>P95</span><strong>{n.p95}</strong></div>
                    <div><span>Missing</span><strong>{n.missing} ({n.missing_pct}%)</strong></div>
                  </div>
                  {_svg_box_plot(n)}
                </div>"""
            )
        elif col.categorical:
            c = col.categorical
            stat_cards.append(
                f"""
                <div class="stat-card">
                  <div class="stat-head"><strong><code>{esc(col.name)}</code></strong><span class="badge badge-cat">{esc(col.inferred_type)}</span></div>
                  <div class="kv">
                    <div><span>Unique</span><strong>{c.unique}</strong></div>
                    <div><span>Avg len</span><strong>{c.avg_length}</strong></div>
                    <div><span>Missing</span><strong>{c.missing} ({c.missing_pct}%)</strong></div>
                  </div>
                  {_svg_bar_chart(c.top_values)}
                </div>"""
            )

    heatmap_section = _html_heatmap(summary.correlations)

    anomaly_section = ""
    if anomalies is not None:
        scatter_svg = _svg_anomaly_scatter(rows, anomalies)
        a_rows = "".join(
            f"<tr><td>{rec.row_index}</td><td><code>{esc(rec.column)}</code></td>"
            f"<td><strong>{rec.value}</strong></td><td>{rec.score}</td><td>{esc(rec.reason)}</td></tr>"
            for rec in anomalies.anomalies[:25]
        )
        anomaly_section = f"""
        <section>
          <h2>Anomaly Detection ({esc(anomalies.method)}, threshold={anomalies.threshold})</h2>
          <p>Found <strong>{anomalies.total_anomalies}</strong> anomalies across
          <strong>{anomalies.anomalous_row_count}</strong> rows.</p>
          {scatter_svg}
          <div class="table-wrap">
            <table>
              <thead><tr><th>Row</th><th>Column</th><th>Value</th><th>Score</th><th>Reason</th></tr></thead>
              <tbody>{a_rows or "<tr><td colspan='5'>No anomalies detected.</td></tr>"}</tbody>
            </table>
          </div>
        </section>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>DataLens Report - {esc(summary.filename)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif; margin: 2rem; color: #0f172a; background: #f4f6fa; }}
    .container {{ max-width: 1040px; margin: 0 auto; background: #fff; padding: 2rem 2.2rem; border-radius: 14px; box-shadow: 0 2px 14px rgba(15,23,42,0.06); }}
    h1 {{ margin-top: 0; font-size: 1.7rem; }}
    h2 {{ margin-top: 2rem; border-bottom: 1px solid #e2e8f0; padding-bottom: 0.4rem; font-size: 1.2rem; }}
    h3 {{ margin-top: 1.25rem; font-size: 1rem; color: #334155; }}
    .muted {{ color: #64748b; font-size: 0.88rem; margin-top: 0.25rem; }}
    .cards {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 1rem; margin: 1.5rem 0; }}
    .card {{ background: #f8fafc; border: 1px solid #e2e8f0; padding: 1rem; border-radius: 10px; }}
    .card .label {{ font-size: 0.82rem; color: #64748b; }}
    .card .value {{ font-size: 1.55rem; font-weight: 800; margin-top: 0.25rem; }}
    .stats-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 1rem; margin-top: 1rem; }}
    .stat-card {{ border: 1px solid #e2e8f0; border-radius: 10px; padding: 1rem; background: #fff; }}
    .stat-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.6rem; }}
    .kv {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.45rem; margin-bottom: 0.6rem; font-size: 0.8rem; }}
    .kv div {{ background: #f8fafc; padding: 0.35rem 0.5rem; border-radius: 6px; }}
    .kv span {{ display: block; color: #64748b; font-size: 0.7rem; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 0.8rem; font-size: 0.88rem; }}
    th, td {{ border-bottom: 1px solid #e2e8f0; padding: 0.55rem 0.7rem; text-align: left; white-space: nowrap; }}
    th {{ background: #f8fafc; font-weight: 600; }}
    .badge {{ background: #dbeafe; color: #1d4ed8; padding: 0.15rem 0.5rem; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }}
    .badge-cat {{ background: #ede9fe; color: #6d28d9; }}
    code {{ background: #f1f5f9; padding: 0.1rem 0.35rem; border-radius: 4px; }}
    .chart-svg {{ display: block; margin-top: 0.4rem; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>DataLens Analysis Report</h1>
    <p class="muted">File: <code>{esc(summary.filename)}</code> &middot; Dataset ID: <code>{esc(summary.dataset_id)}</code></p>
    <div class="cards">
      <div class="card"><div class="label">Rows</div><div class="value">{summary.row_count}</div></div>
      <div class="card"><div class="label">Columns</div><div class="value">{summary.column_count}</div></div>
      <div class="card"><div class="label">Duplicates</div><div class="value">{summary.duplicate_rows}</div></div>
      <div class="card"><div class="label">Missing %</div><div class="value">{summary.missing_pct}%</div></div>
    </div>
    <section>
      <h2>Column Statistics &amp; Distributions</h2>
      <div class="stats-grid">{"".join(stat_cards)}</div>
    </section>
    {heatmap_section}
    {anomaly_section}
  </div>
</body>
</html>
"""
