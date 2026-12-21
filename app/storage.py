"""Thread-safe local filesystem storage for datasets."""

from __future__ import annotations

import csv
import io
import json
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings
from app.models import DatasetMeta
from app.parser import build_column_infos


class DatasetNotFoundError(KeyError):
    """Raised when a dataset_id does not exist."""


class DatasetStore:
    """Persists dataset metadata and normalized CSV rows under data_dir."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or settings.data_dir
        self._lock = threading.RLock()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _dataset_dir(self, dataset_id: str) -> Path:
        return self.base_dir / dataset_id

    def _meta_path(self, dataset_id: str) -> Path:
        return self._dataset_dir(dataset_id) / "meta.json"

    def _data_path(self, dataset_id: str) -> Path:
        return self._dataset_dir(dataset_id) / "data.csv"

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _write_csv(path: Path, headers: list[str], rows: list[dict[str, str]]) -> None:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        path.write_text(buf.getvalue(), encoding="utf-8")

    @staticmethod
    def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
        text = path.read_text(encoding="utf-8")
        reader = csv.DictReader(io.StringIO(text))
        headers = list(reader.fieldnames or [])
        rows = [dict(r) for r in reader]
        return headers, rows

    def create(
        self,
        filename: str,
        source_format: str,
        headers: list[str],
        rows: list[dict[str, str]],
        cleaning_history: list[dict[str, Any]] | None = None,
    ) -> DatasetMeta:
        with self._lock:
            dataset_id = uuid.uuid4().hex[:12]
            ds_dir = self._dataset_dir(dataset_id)
            ds_dir.mkdir(parents=True, exist_ok=True)

            now = self._now_iso()
            meta = DatasetMeta(
                dataset_id=dataset_id,
                filename=filename,
                source_format=source_format,
                row_count=len(rows),
                column_count=len(headers),
                columns=build_column_infos(headers, rows),
                created_at=now,
                updated_at=now,
                cleaning_history=cleaning_history or [],
            )
            self._write_csv(self._data_path(dataset_id), headers, rows)
            self._meta_path(dataset_id).write_text(
                meta.model_dump_json(indent=2), encoding="utf-8"
            )
            return meta

    def update(
        self,
        dataset_id: str,
        headers: list[str],
        rows: list[dict[str, str]],
        history_entry: dict[str, Any] | None = None,
    ) -> DatasetMeta:
        with self._lock:
            meta = self.get_meta(dataset_id)
            history = list(meta.cleaning_history)
            if history_entry:
                history.append(history_entry)
            updated = meta.model_copy(
                update={
                    "row_count": len(rows),
                    "column_count": len(headers),
                    "columns": build_column_infos(headers, rows),
                    "updated_at": self._now_iso(),
                    "cleaning_history": history,
                }
            )
            self._write_csv(self._data_path(dataset_id), headers, rows)
            self._meta_path(dataset_id).write_text(
                updated.model_dump_json(indent=2), encoding="utf-8"
            )
            return updated

    def get_meta(self, dataset_id: str) -> DatasetMeta:
        with self._lock:
            meta_file = self._meta_path(dataset_id)
            if not meta_file.exists():
                raise DatasetNotFoundError(f"Dataset '{dataset_id}' not found.")
            return DatasetMeta.model_validate_json(meta_file.read_text(encoding="utf-8"))

    def load(self, dataset_id: str) -> tuple[DatasetMeta, list[str], list[dict[str, str]]]:
        with self._lock:
            meta = self.get_meta(dataset_id)
            headers, rows = self._read_csv(self._data_path(dataset_id))
            return meta, headers, rows

    def list_all(self) -> list[DatasetMeta]:
        with self._lock:
            items: list[DatasetMeta] = []
            for entry in self.base_dir.iterdir():
                if not entry.is_dir():
                    continue
                meta_file = entry / "meta.json"
                if meta_file.exists():
                    try:
                        data = json.loads(meta_file.read_text(encoding="utf-8"))
                        items.append(DatasetMeta.model_validate(data))
                    except Exception:
                        continue
            items.sort(key=lambda m: m.created_at, reverse=True)
            return items

    def delete(self, dataset_id: str) -> None:
        with self._lock:
            ds_dir = self._dataset_dir(dataset_id)
            if not ds_dir.exists():
                raise DatasetNotFoundError(f"Dataset '{dataset_id}' not found.")
            shutil.rmtree(ds_dir)

    def count(self) -> int:
        return len(self.list_all())


store = DatasetStore()
