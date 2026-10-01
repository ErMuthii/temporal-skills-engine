"""Small, validating JSONL readers and atomic writers for private annotations."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError


def read_jsonl[ModelT: BaseModel](path: Path, model_type: type[ModelT]) -> list[ModelT]:
    """Validate each row without copying sensitive source content into errors."""

    rows: list[ModelT] = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            try:
                rows.append(model_type.model_validate_json(line))
            except (ValidationError, ValueError) as error:
                raise ValueError(
                    f"Invalid {model_type.__name__} at {path.name}:{line_number}"
                ) from error
    return rows


def write_jsonl(path: Path, rows: Sequence[BaseModel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as stream:
        temporary_path = Path(stream.name)
        for row in rows:
            stream.write(row.model_dump_json() + "\n")
    os.replace(temporary_path, path)


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as stream:
        temporary_path = Path(stream.name)
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    os.replace(temporary_path, path)
