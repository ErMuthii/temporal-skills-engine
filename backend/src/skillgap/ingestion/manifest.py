"""Provenance manifest helpers for file-based ingestion runs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

PARSER_VERSION = "0.1.0"


def utc_now() -> datetime:
    return datetime.now(UTC)


def sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file without loading it into memory."""

    digest = sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class IngestionManifest:
    schema_version: str
    source_type: str
    source_file: str
    source_sha256: str
    source_size_bytes: int
    parser_version: str
    started_at: str
    completed_at: str
    parameters: Mapping[str, Any]
    record_counts: Mapping[str, int]
    warnings: Mapping[str, int]
    output_file: str
    output_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
