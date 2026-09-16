"""File pipeline for vacancy splitting, quarantine and review routing."""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from skillgap.ingestion.manifest import sha256_file, utc_now
from skillgap.preprocessing.models import QuarantineRecord, StagedEmailAlertInput
from skillgap.preprocessing.vacancy_splitter import split_alert

PROCESSOR_VERSION = "0.1.0"


class _AtomicJsonlWriter:
    def __init__(self, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        self.destination = destination
        # The writer deliberately owns this stream across many input records;
        # commit() or abort() closes it deterministically.
        self._stream = tempfile.NamedTemporaryFile(  # noqa: SIM115
            mode="w",
            encoding="utf-8",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        )
        self._temporary_path = Path(self._stream.name)

    def write(self, model: BaseModel) -> None:
        self._stream.write(json.dumps(model.model_dump(mode="json"), ensure_ascii=False) + "\n")

    def commit(self) -> None:
        self._stream.close()
        os.replace(self._temporary_path, self.destination)

    def abort(self) -> None:
        self._stream.close()
        self._temporary_path.unlink(missing_ok=True)


def _quarantine_for_alert(
    alert: StagedEmailAlertInput,
    *,
    line_number: int,
    reasons: list[str],
) -> QuarantineRecord:
    if "message_exceeded_size_limit" in reasons:
        recovery_action = (
            "Re-extract this source message with a larger bounded limit or an "
            "attachment-aware parser, then review it before admission."
        )
    else:
        recovery_action = "Review the original message and supply a readable supported body."
    return QuarantineRecord(
        source_line_number=line_number,
        source_message_key=alert.message_key,
        source_message_index=alert.source_message_index,
        source_sent_at=alert.sent_at,
        source_subject=alert.subject,
        reason_codes=sorted(set(reasons)),
        recovery_action=recovery_action,
    )


def _invalid_record(line_number: int) -> QuarantineRecord:
    return QuarantineRecord(
        source_line_number=line_number,
        source_message_key=None,
        source_message_index=None,
        source_sent_at=None,
        source_subject=None,
        reason_codes=["invalid_staging_record"],
        recovery_action="Repair or regenerate this JSONL record from the source archive.",
    )


def _write_manifest(path: Path, value: dict[str, Any]) -> None:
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


def split_staging_file(
    input_path: Path,
    output_path: Path,
    quarantine_path: Path,
    review_path: Path,
    *,
    manifest_path: Path | None = None,
) -> dict[str, object]:
    """Transform staged alerts while isolating records unsafe for analysis."""

    resolved_paths = {
        input_path.resolve(),
        output_path.resolve(),
        quarantine_path.resolve(),
        review_path.resolve(),
    }
    if len(resolved_paths) != 4:
        raise ValueError("input, output, quarantine and review paths must be different")

    manifest_path = manifest_path or output_path.with_suffix(f"{output_path.suffix}.manifest.json")
    started_at = utc_now()
    source_sha256 = sha256_file(input_path)
    counts: Counter[str] = Counter()
    warnings: Counter[str] = Counter()

    candidate_writer = _AtomicJsonlWriter(output_path)
    quarantine_writer = _AtomicJsonlWriter(quarantine_path)
    review_writer = _AtomicJsonlWriter(review_path)
    writers = (candidate_writer, quarantine_writer, review_writer)

    try:
        with input_path.open(encoding="utf-8") as source:
            for line_number, line in enumerate(source, start=1):
                counts["input_records"] += 1
                try:
                    value = json.loads(line)
                    alert = StagedEmailAlertInput.model_validate(value)
                except (json.JSONDecodeError, ValidationError, TypeError):
                    quarantine_writer.write(_invalid_record(line_number))
                    counts["alerts_quarantined"] += 1
                    counts["invalid_staging_records"] += 1
                    warnings["invalid_staging_record"] += 1
                    continue

                quarantine_reasons = [
                    warning
                    for warning in alert.warnings
                    if warning in {"message_exceeded_size_limit", "no_readable_body"}
                ]
                if alert.truncated and "message_exceeded_size_limit" not in quarantine_reasons:
                    quarantine_reasons.append("message_exceeded_size_limit")
                if not alert.text.strip() and "no_readable_body" not in quarantine_reasons:
                    quarantine_reasons.append("no_readable_body")

                if quarantine_reasons:
                    quarantine_writer.write(
                        _quarantine_for_alert(
                            alert,
                            line_number=line_number,
                            reasons=quarantine_reasons,
                        )
                    )
                    counts["alerts_quarantined"] += 1
                    warnings.update(quarantine_reasons)
                    continue

                result = split_alert(alert)
                if result.used_fallback:
                    counts["fallback_alerts"] += 1
                if len(result.candidates) > 1:
                    counts["alerts_with_multiple_candidates"] += 1

                for candidate in result.candidates:
                    candidate_writer.write(candidate)
                    counts["candidates_written"] += 1
                    warnings.update(candidate.warnings)
                for issue in result.review_issues:
                    review_writer.write(issue)
                    counts["review_issues_written"] += 1
    except Exception:
        for writer in writers:
            writer.abort()
        raise

    for writer in writers:
        writer.commit()

    completed_at = utc_now()
    manifest: dict[str, Any] = {
        "schema_version": "transformation-manifest/v1",
        "transformation": "email-alert-to-vacancy-candidate",
        "processor_version": PROCESSOR_VERSION,
        "started_at": started_at.isoformat(),
        "completed_at": completed_at.isoformat(),
        "input": {
            "file": input_path.name,
            "sha256": source_sha256,
            "size_bytes": input_path.stat().st_size,
        },
        "outputs": {
            "candidates": {
                "file": output_path.name,
                "sha256": sha256_file(output_path),
            },
            "quarantine": {
                "file": quarantine_path.name,
                "sha256": sha256_file(quarantine_path),
            },
            "review_issues": {
                "file": review_path.name,
                "sha256": sha256_file(review_path),
            },
        },
        "record_counts": dict(counts),
        "warnings": dict(warnings),
    }
    _write_manifest(manifest_path, manifest)

    return {
        "input_file": input_path.name,
        "output": str(output_path),
        "quarantine": str(quarantine_path),
        "review": str(review_path),
        "manifest": str(manifest_path),
        "record_counts": dict(counts),
        "warnings": dict(warnings),
    }
