"""End-to-end tests for DataLens API using unittest + FastAPI TestClient."""

from __future__ import annotations

import io
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.storage import DatasetStore


def _build_minimal_xlsx(rows: list[list[str]]) -> bytes:
    """Create a tiny valid .xlsx workbook in memory for parser testing."""
    sheet_rows = []
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            col_letter = chr(ord("A") + c_idx)
            ref = f"{col_letter}{r_idx}"
            if val.replace(".", "", 1).isdigit():
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{val}</t></is></c>')
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        "</worksheet>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Metrics" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


class DataLensApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="datalens_test_"))
        self.orig_store = main.store
        main.store = DatasetStore(base_dir=self.tmp_dir)
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        main.store = self.orig_store
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_health_and_root(self) -> None:
        r_root = self.client.get("/")
        self.assertEqual(r_root.status_code, 200)
        self.assertIn("text/html", r_root.headers["content-type"])
        self.assertIn("DataLens Studio", r_root.text)

        r_js = self.client.get("/static/app.js")
        self.assertEqual(r_js.status_code, 200)

        r_info = self.client.get("/api/v1/info")
        self.assertEqual(r_info.status_code, 200)
        self.assertEqual(r_info.json()["docs"], "/docs")

        r_health = self.client.get("/api/v1/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json()["status"], "ok")
        self.assertEqual(r_health.json()["datasets_count"], 0)

    def test_load_sample_clean_summary_anomaly_export(self) -> None:
        # 1. Load sample dataset
        r = self.client.post("/api/v1/datasets/load-sample")
        self.assertEqual(r.status_code, 201)
        ds_id = r.json()["dataset_id"]
        self.assertEqual(r.json()["row_count"], 22)

        # 2. List and get preview
        r_list = self.client.get("/api/v1/datasets")
        self.assertEqual(r_list.json()["total"], 1)

        r_detail = self.client.get(f"/api/v1/datasets/{ds_id}?limit=3")
        self.assertEqual(r_detail.status_code, 200)
        self.assertEqual(len(r_detail.json()["preview"]), 3)

        # 3. Clean (save as new)
        r_clean = self.client.post(
            f"/api/v1/datasets/{ds_id}/clean",
            json={
                "drop_duplicates": True,
                "trim_whitespace": True,
                "drop_empty_rows": True,
                "missing_strategy": "fill_median",
                "save_as_new": True,
            },
        )
        self.assertEqual(r_clean.status_code, 200)
        report = r_clean.json()
        self.assertTrue(report["saved_as_new"])
        self.assertEqual(report["empty_rows_removed"], 1)
        self.assertEqual(report["duplicates_removed"], 1)
        self.assertGreaterEqual(report["whitespace_trimmed_cells"], 1)
        self.assertGreaterEqual(report["missing_values_filled"], 2)
        cleaned_id = report["dataset_id"]
        self.assertEqual(report["rows_after"], 20)

        # 4. Statistical summary
        r_sum = self.client.get(f"/api/v1/datasets/{cleaned_id}/summary")
        self.assertEqual(r_sum.status_code, 200)
        summary = r_sum.json()
        self.assertEqual(summary["duplicate_rows"], 0)
        self.assertEqual(summary["missing_cells"], 0)
        self.assertIsNotNone(summary["correlations"])

        # 5. Anomaly detection (row 1013 has units=50, revenue=14950)
        for method in ("iqr", "zscore", "modified_zscore"):
            r_anom = self.client.post(
                f"/api/v1/datasets/{cleaned_id}/anomalies",
                json={"method": method, "columns": ["revenue"]},
            )
            self.assertEqual(r_anom.status_code, 200)
            data = r_anom.json()
            self.assertGreaterEqual(data["total_anomalies"], 1)
            self.assertEqual(data["anomalies"][0]["value"], 14950.0)

        # 6. Exports
        for fmt, expected_ct in (
            ("csv", "text/csv"),
            ("json", "application/json"),
            ("markdown", "text/markdown"),
            ("html", "text/html"),
        ):
            r_exp = self.client.get(f"/api/v1/datasets/{cleaned_id}/export?format={fmt}")
            self.assertEqual(r_exp.status_code, 200)
            self.assertIn(expected_ct, r_exp.headers["content-type"])
            self.assertGreater(len(r_exp.text), 50)

        # 7. Delete
        r_del = self.client.delete(f"/api/v1/datasets/{ds_id}")
        self.assertEqual(r_del.status_code, 204)
        self.assertEqual(self.client.get(f"/api/v1/datasets/{ds_id}").status_code, 404)

    def test_upload_xlsx_and_sheet_selection(self) -> None:
        xlsx_bytes = _build_minimal_xlsx(
            [
                ["name", "score", "passed"],
                ["Alice", "95", "true"],
                ["Bob", "82", "true"],
                ["Charlie", "41", "false"],
            ]
        )
        r = self.client.post(
            "/api/v1/datasets/upload?sheet=Metrics",
            files={
                "file": (
                    "scores.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(r.status_code, 201)
        meta = r.json()
        self.assertEqual(meta["source_format"], "xlsx")
        self.assertEqual(meta["row_count"], 3)
        col_types = {c["name"]: c["inferred_type"] for c in meta["columns"]}
        self.assertEqual(col_types["score"], "numeric")

    def test_reject_unsupported_format_and_empty_file(self) -> None:
        r_bad = self.client.post(
            "/api/v1/datasets/upload",
            files={"file": ("notes.txt", b"hello world", "text/plain")},
        )
        self.assertEqual(r_bad.status_code, 400)

        r_empty = self.client.post(
            "/api/v1/datasets/upload",
            files={"file": ("empty.csv", b"", "text/csv")},
        )
        self.assertEqual(r_empty.status_code, 400)

    def test_pagination_search_sort_groupby_timeseries_and_html_svgs(self) -> None:
        r = self.client.post("/api/v1/datasets/load-sample")
        ds_id = r.json()["dataset_id"]

        # Clean with median fill
        r_clean = self.client.post(
            f"/api/v1/datasets/{ds_id}/clean",
            json={
                "drop_duplicates": True,
                "trim_whitespace": True,
                "drop_empty_rows": True,
                "missing_strategy": "fill_median",
                "outlier_action": "none",
                "save_as_new": True,
            },
        )
        self.assertEqual(r_clean.status_code, 200)
        cleaned_id = r_clean.json()["dataset_id"]

        # Pagination, search, and sort
        r_page = self.client.get(f"/api/v1/datasets/{cleaned_id}?offset=5&limit=5&sort_by=revenue&sort_dir=desc")
        self.assertEqual(r_page.status_code, 200)
        page = r_page.json()
        self.assertEqual(page["total_filtered"], 20)
        self.assertEqual(len(page["preview"]), 5)

        r_search = self.client.get(f"/api/v1/datasets/{cleaned_id}?search=electronics")
        self.assertEqual(r_search.status_code, 200)
        self.assertEqual(r_search.json()["total_filtered"], 8)

        # Group By
        r_gb = self.client.post(
            f"/api/v1/datasets/{cleaned_id}/groupby",
            json={"group_by": "region", "metric_column": "revenue", "agg": "sum"},
        )
        self.assertEqual(r_gb.status_code, 200)
        gb = r_gb.json()
        self.assertEqual(gb["total_groups"], 4)
        self.assertEqual(gb["buckets"][0]["group"], "East")

        # Timeseries
        r_ts = self.client.post(
            f"/api/v1/datasets/{cleaned_id}/timeseries",
            json={"date_column": "order_date", "metric_column": "revenue", "agg": "sum", "granularity": "week"},
        )
        self.assertEqual(r_ts.status_code, 200)
        self.assertGreaterEqual(len(r_ts.json()["points"]), 2)

        # HTML report contains embedded SVGs and heatmap
        r_html = self.client.get(f"/api/v1/datasets/{cleaned_id}/export?format=html")
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("<svg", r_html.text)
        self.assertIn("Correlation Matrix", r_html.text)
        self.assertIn("Distribution &amp; Outliers", r_html.text)

    def test_advanced_cleaning_column_strategies_and_outlier_clip(self) -> None:
        r = self.client.post("/api/v1/datasets/load-sample")
        ds_id = r.json()["dataset_id"]

        r_clean = self.client.post(
            f"/api/v1/datasets/{ds_id}/clean",
            json={
                "drop_duplicates": True,
                "trim_whitespace": True,
                "drop_empty_rows": True,
                "missing_strategy": "keep",
                "column_strategies": {"discount_pct": "fill_zero", "customer_rating": "fill_median"},
                "outlier_action": "clip",
                "outlier_method": "iqr",
                "save_as_new": True,
            },
        )
        self.assertEqual(r_clean.status_code, 200)
        report = r_clean.json()
        self.assertGreaterEqual(report["missing_values_filled"], 2)
        self.assertGreaterEqual(report["outliers_handled"], 1)


if __name__ == "__main__":
    unittest.main()
