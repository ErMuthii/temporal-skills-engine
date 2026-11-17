"""Private, blind review of a frozen OpenJobData eligibility sample."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from skillgap.market.eligibility_eval import ELIGIBILITY_REVIEW_VERSION

HEX_KEY = re.compile(r"[0-9a-f]{64}\Z")
MAX_SAMPLE_BYTES = 4_000_000


class EligibilityReviewRepository:
    def __init__(self, root: Path):
        self.root = root / "processed" / "eligibility_review"

    def _active_dir(self) -> Path | None:
        pointer = self.root / "active.json"
        if not pointer.exists():
            return None
        sample_id = json.loads(pointer.read_text())["sample_id"]
        if not isinstance(sample_id, str) or not HEX_KEY.fullmatch(sample_id):
            raise ValueError("Invalid active review pointer")
        return self.root / sample_id

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".eligibility-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def import_sample(self, manifest: dict[str, Any], sample_text: str) -> dict[str, Any]:
        sample_id = manifest.get("sample_id")
        if not isinstance(sample_id, str) or not HEX_KEY.fullmatch(sample_id):
            raise ValueError("Invalid sample ID")
        if manifest.get("version") != ELIGIBILITY_REVIEW_VERSION:
            raise ValueError("Unsupported eligibility sample version")
        if manifest.get("source_complete") is not True:
            raise ValueError("Only complete-source eligibility samples can be reviewed")
        raw = sample_text.encode("utf-8")
        if len(raw) > MAX_SAMPLE_BYTES:
            raise ValueError("Sample exceeds the private review size limit")
        if hashlib.sha256(raw).hexdigest() != manifest.get("sample_sha256"):
            raise ValueError("Sample checksum does not match manifest")
        rows = self._parse_rows(sample_text)
        if len(rows) != manifest.get("sample_count") or not 3 <= len(rows) <= 96:
            raise ValueError("Sample row count does not match manifest")
        active = self._active_dir()
        if active is not None and active.name != sample_id:
            raise ValueError("Finish or archive the active review before importing another sample")
        target = self.root / sample_id
        for name, content in (("manifest.json", json.dumps(manifest, sort_keys=True)),
                              ("sample.jsonl", sample_text)):
            path = target / name
            if path.exists() and path.read_text() != content:
                raise ValueError("Existing sample differs from the imported file")
            if not path.exists():
                self._atomic_write(path, content)
        self._atomic_write(self.root / "active.json", json.dumps({"sample_id": sample_id}))
        return self.status()

    @staticmethod
    def _parse_rows(sample_text: str) -> list[dict[str, Any]]:
        rows = [json.loads(line) for line in sample_text.split("\n") if line.strip()]
        keys: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Malformed eligibility sample row")
            key = row.get("posting_key")
            if (not isinstance(key, str) or not HEX_KEY.fullmatch(key) or key in keys
                    or not isinstance(row.get("title"), str)
                    or not isinstance(row.get("description_text"), str)
                    or not isinstance(row.get("source_row_sha256"), str)
                    or not HEX_KEY.fullmatch(row["source_row_sha256"])):
                raise ValueError("Malformed or duplicate eligibility sample row")
            keys.add(key)
        return rows

    def _load(self) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, dict[str, Any]]]:
        directory = self._active_dir()
        if directory is None:
            raise FileNotFoundError("No eligibility sample has been imported")
        manifest = json.loads((directory / "manifest.json").read_text())
        sample_text = (directory / "sample.jsonl").read_text()
        if hashlib.sha256(sample_text.encode()).hexdigest() != manifest["sample_sha256"]:
            raise ValueError("Stored eligibility sample checksum mismatch")
        rows = self._parse_rows(sample_text)
        labels_path = directory / "reviews.jsonl"
        labels = (
            [json.loads(line) for line in labels_path.read_text().splitlines() if line.strip()]
            if labels_path.exists() else []
        )
        by_key = {label["posting_key"]: label for label in labels}
        known_keys = {row["posting_key"] for row in rows}
        if len(by_key) != len(labels) or not set(by_key).issubset(known_keys):
            raise ValueError("Stored eligibility reviews need repair")
        return manifest, rows, by_key

    @staticmethod
    def _blind(row: dict[str, Any], label: dict[str, Any] | None) -> dict[str, Any]:
        return {key: row[key] for key in (
            "posting_key", "title", "description_text", "posted_at", "source_row_sha256"
        )} | {"label": label}

    def status(self) -> dict[str, Any]:
        try:
            manifest, rows, labels = self._load()
        except FileNotFoundError:
            return {"sample_id": None, "total": 0, "labelled": 0, "pending": 0}
        return {"sample_id": manifest["sample_id"], "total": len(rows),
                "labelled": len(labels), "pending": len(rows) - len(labels)}

    def next_item(self) -> dict[str, Any] | None:
        _, rows, labels = self._load()
        return next(
            (self._blind(row, None) for row in rows if row["posting_key"] not in labels), None
        )

    def labelled_items(self) -> list[dict[str, Any]]:
        _, rows, labels = self._load()
        return [self._blind(row, labels[row["posting_key"]]) for row in rows
                if row["posting_key"] in labels]

    def get_item(self, key: str) -> dict[str, Any] | None:
        _, rows, labels = self._load()
        return next((self._blind(row, labels.get(key)) for row in rows
                     if row["posting_key"] == key), None)

    def save(self, key: str, source_hash: str, technical_role: bool,
             note: str, *, replace: bool = False) -> dict[str, Any]:
        manifest, rows, labels = self._load()
        row = next((item for item in rows if item["posting_key"] == key), None)
        if row is None:
            raise KeyError("Posting is not in the active review sample")
        if row["source_row_sha256"] != source_hash:
            raise ValueError("Source text has changed; reload before saving")
        if key in labels and not replace:
            raise FileExistsError("Review already exists; use explicit revision")
        labels[key] = {"posting_key": key, "technical_role": technical_role,
                       "source_row_sha256": source_hash, "note": note.strip(),
                       "review_method": "blind_manual", "sample_id": manifest["sample_id"]}
        directory = self.root / manifest["sample_id"]
        content = "".join(json.dumps(labels[item["posting_key"]], sort_keys=True) + "\n"
                          for item in rows if item["posting_key"] in labels)
        self._atomic_write(directory / "reviews.jsonl", content)
        return self._blind(row, labels[key])

    def export_reviews(self) -> str:
        status = self.status()
        if status["pending"] or not status["total"]:
            raise ValueError("Finish every blind review before exporting")
        path: Path = self.root / status["sample_id"] / "reviews.jsonl"
        return path.read_text()
