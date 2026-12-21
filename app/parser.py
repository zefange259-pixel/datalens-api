"""Parsers for CSV, TSV, and XLSX files plus column type inference."""

from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from datetime import datetime
from typing import Any

from defusedxml import ElementTree as ET

from app.models import ColumnInfo, ColumnType

NULL_TOKENS = {"", "na", "n/a", "null", "none", "nan", "-", "--", "nil"}
BOOL_TOKENS = {"true", "false", "yes", "no"}

_DATE_PATTERNS = (
    re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    re.compile(r"^\d{4}/\d{2}/\d{2}$"),
    re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$"),
)


class ParseError(ValueError):
    """Raised when an uploaded file cannot be parsed."""


def is_missing(value: Any) -> bool:
    """Return True if a cell value represents a missing/null value."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    text = str(value).strip().lower()
    return text in NULL_TOKENS


def to_float(value: Any) -> float | None:
    """Attempt to convert a value to a finite float."""
    if is_missing(value):
        return None
    text = str(value).strip().replace(",", "")
    if text.endswith("%") and len(text) > 1:
        text = text[:-1].strip()
    try:
        num = float(text)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def is_datetime_like(value: str) -> bool:
    """Return True if string looks like an ISO date or datetime."""
    text = value.strip()
    if any(p.match(text) for p in _DATE_PATTERNS):
        return True
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            datetime.strptime(text, fmt)
            return True
        except ValueError:
            continue
    return False


def _col_letters_to_index(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(idx - 1, 0)


def _normalize_headers(raw_headers: list[Any]) -> list[str]:
    seen: dict[str, int] = {}
    headers: list[str] = []
    for i, item in enumerate(raw_headers):
        name = str(item).strip() if item is not None else ""
        if not name:
            name = f"column_{i + 1}"
        count = seen.get(name, 0)
        seen[name] = count + 1
        headers.append(f"{name}_{count + 1}" if count > 0 else name)
    return headers


def _decode_bytes(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def parse_delimited(content: bytes, delimiter: str = ",") -> tuple[list[str], list[dict[str, str]]]:
    """Parse CSV or TSV bytes into (headers, rows)."""
    text = _decode_bytes(content)
    if not text.strip():
        raise ParseError("Uploaded file is empty.")

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    raw_rows = list(reader)
    if not raw_rows:
        raise ParseError("Uploaded file contains no rows.")

    headers = _normalize_headers(raw_rows[0])
    num_cols = len(headers)
    rows: list[dict[str, str]] = []
    for raw in raw_rows[1:]:
        padded = raw + [""] * max(0, num_cols - len(raw))
        rows.append({headers[i]: padded[i] for i in range(num_cols)})
    return headers, rows


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_xlsx(content: bytes, sheet_name: str | None = None) -> tuple[list[str], list[dict[str, str]]]:
    """Parse an .xlsx file using zipfile + defusedxml (no heavy dependencies)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ParseError("Invalid .xlsx file (corrupted or not a zip archive).") from exc

    with zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            raise ParseError("Invalid .xlsx file: missing xl/workbook.xml.")

        # Shared strings table
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            sst_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sst_root:
                if _local_tag(si.tag) != "si":
                    continue
                parts: list[str] = []
                for node in si.iter():
                    if _local_tag(node.tag) == "t" and node.text is not None:
                        parts.append(node.text)
                shared_strings.append("".join(parts))

        # Map workbook sheet rId -> path
        rels: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root:
                rid = rel.attrib.get("Id")
                target = rel.attrib.get("Target", "")
                if rid and target:
                    target = target.lstrip("/")
                    if not target.startswith("xl/"):
                        target = f"xl/{target}"
                    rels[rid] = target

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets: list[tuple[str, str]] = []
        for node in wb_root.iter():
            if _local_tag(node.tag) == "sheet":
                s_name = node.attrib.get("name", "Sheet1")
                rid = ""
                for k, v in node.attrib.items():
                    if k.endswith("}id") or k == "r:id":
                        rid = v
                        break
                path = rels.get(rid, "")
                if path in names:
                    sheets.append((s_name, path))

        if not sheets:
            # Fallback to first worksheet file found
            candidates = sorted(n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n))
            if not candidates:
                raise ParseError("No worksheets found in .xlsx file.")
            sheets.append(("Sheet1", candidates[0]))

        target_path = sheets[0][1]
        if sheet_name:
            matched = next((p for n, p in sheets if n.lower() == sheet_name.lower()), None)
            if not matched:
                available = ", ".join(n for n, _ in sheets)
                raise ParseError(f"Sheet '{sheet_name}' not found. Available sheets: {available}")
            target_path = matched

        sheet_root = ET.fromstring(zf.read(target_path))
        matrix: list[list[str]] = []
        max_col = 0
        for row_elem in sheet_root.iter():
            if _local_tag(row_elem.tag) != "row":
                continue
            row_map: dict[int, str] = {}
            next_idx = 0
            for cell in row_elem:
                if _local_tag(cell.tag) != "c":
                    continue
                ref = cell.attrib.get("r", "")
                col_idx = _col_letters_to_index(ref) if ref else next_idx
                next_idx = col_idx + 1
                ctype = cell.attrib.get("t", "")

                value = ""
                if ctype == "inlineStr":
                    parts = [n.text for n in cell.iter() if _local_tag(n.tag) == "t" and n.text]
                    value = "".join(parts)
                else:
                    v_node = next((c for c in cell if _local_tag(c.tag) == "v"), None)
                    raw_val = v_node.text if (v_node is not None and v_node.text is not None) else ""
                    if ctype == "s":
                        try:
                            value = shared_strings[int(raw_val)]
                        except (ValueError, IndexError):
                            value = raw_val
                    elif ctype == "b":
                        value = "true" if raw_val == "1" else "false"
                    else:
                        value = raw_val
                row_map[col_idx] = value
                if col_idx + 1 > max_col:
                    max_col = col_idx + 1
            if row_map:
                matrix.append([row_map.get(i, "") for i in range(max_col)])

        if not matrix:
            raise ParseError("Selected worksheet is empty.")

        # Pad all rows to max_col
        for r in matrix:
            if len(r) < max_col:
                r.extend([""] * (max_col - len(r)))

        headers = _normalize_headers(matrix[0])
        rows = [{headers[i]: r[i] for i in range(len(headers))} for r in matrix[1:]]
        return headers, rows


def parse_file(
    filename: str,
    content: bytes,
    sheet_name: str | None = None,
) -> tuple[str, list[str], list[dict[str, str]]]:
    """Dispatch parsing based on file extension."""
    lower = filename.lower()
    if lower.endswith(".csv"):
        headers, rows = parse_delimited(content, delimiter=",")
        return "csv", headers, rows
    if lower.endswith(".tsv"):
        headers, rows = parse_delimited(content, delimiter="\t")
        return "tsv", headers, rows
    if lower.endswith(".xlsx"):
        headers, rows = parse_xlsx(content, sheet_name=sheet_name)
        return "xlsx", headers, rows
    raise ParseError("Unsupported file format. Please upload a .csv, .tsv, or .xlsx file.")


def infer_column_type(values: list[str]) -> ColumnType:
    """Infer a column's semantic type from its string values."""
    non_null = [v.strip() for v in values if not is_missing(v)]
    if not non_null:
        return "empty"

    total = len(non_null)
    num_count = sum(1 for v in non_null if to_float(v) is not None)
    if num_count / total >= 0.85:
        return "numeric"

    bool_count = sum(1 for v in non_null if v.lower() in BOOL_TOKENS)
    if bool_count / total >= 0.9:
        return "boolean"

    dt_count = sum(1 for v in non_null if is_datetime_like(v))
    if dt_count / total >= 0.85:
        return "datetime"

    return "categorical"


def build_column_infos(headers: list[str], rows: list[dict[str, str]]) -> list[ColumnInfo]:
    """Build ColumnInfo list for all columns."""
    total_rows = len(rows)
    infos: list[ColumnInfo] = []
    for col in headers:
        col_values = [r.get(col, "") for r in rows]
        non_null_vals = [v.strip() for v in col_values if not is_missing(v)]
        non_null_count = len(non_null_vals)
        null_count = total_rows - non_null_count
        null_pct = round((null_count / total_rows) * 100, 2) if total_rows > 0 else 0.0
        unique_count = len(set(non_null_vals))
        infos.append(
            ColumnInfo(
                name=col,
                inferred_type=infer_column_type(col_values),
                non_null_count=non_null_count,
                null_count=null_count,
                null_pct=null_pct,
                unique_count=unique_count,
            )
        )
    return infos
