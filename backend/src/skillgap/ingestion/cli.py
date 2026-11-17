"""Inspect an MBOX archive or extract privacy-reduced staging records."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from datetime import UTC
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any

from skillgap.ingestion.email import extract_staged_alert, iter_headers, iter_messages
from skillgap.ingestion.manifest import (
    PARSER_VERSION,
    IngestionManifest,
    sha256_file,
    utc_now,
)
from skillgap.preprocessing.pipeline import split_staging_file


def inspect_mailbox(path: Path, *, include_subjects: bool = False) -> dict[str, object]:
    """Return aggregate header metadata without reading complete message bodies."""

    sender_domains: Counter[str] = Counter()
    years: Counter[str] = Counter()
    subjects: Counter[str] = Counter()
    total = 0

    for _, message in iter_headers(path):
        total += 1
        sender = parseaddr(str(message.get("From", "")))[1].lower()
        domain = sender.rsplit("@", 1)[-1] if "@" in sender else "unknown"
        sender_domains[domain] += 1

        if include_subjects:
            subjects[str(message.get("Subject", "")).strip()[:160]] += 1

        date_header = message.get("Date")
        if not date_header:
            years["unknown"] += 1
            continue
        try:
            parsed = parsedate_to_datetime(str(date_header))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            years[str(parsed.year)] += 1
        except (TypeError, ValueError, OverflowError):
            years["invalid"] += 1

    result: dict[str, object] = {
        "input_file": path.name,
        "size_bytes": path.stat().st_size,
        "message_count": total,
        "years": dict(years.most_common()),
        "top_sender_domains": sender_domains.most_common(20),
    }
    if include_subjects:
        result["top_subjects"] = subjects.most_common(20)
    return result


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
        json.dump(value, temporary, indent=2, ensure_ascii=False)
        temporary.write("\n")
    os.replace(temporary_path, path)


def extract_mailbox(
    input_path: Path,
    output_path: Path,
    *,
    manifest_path: Path | None = None,
    limit: int | None = None,
    max_message_mb: int = 20,
    max_body_characters: int = 200_000,
) -> dict[str, object]:
    """Extract staging JSONL and a provenance manifest from an MBOX archive."""

    if input_path.resolve() == output_path.resolve():
        raise ValueError("input and output paths must be different")
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")
    if max_message_mb < 1:
        raise ValueError("max_message_mb must be at least 1")
    if max_body_characters < 1:
        raise ValueError("max_body_characters must be at least 1")

    manifest_path = manifest_path or output_path.with_suffix(f"{output_path.suffix}.manifest.json")
    started_at = utc_now()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    written = 0
    duplicates = 0
    warnings: Counter[str] = Counter()

    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=output_path.parent,
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        delete=False,
    ) as output:
        temporary_output_path = Path(output.name)
        try:
            for raw in iter_messages(
                input_path,
                limit=limit,
                max_message_bytes=max_message_mb * 1024 * 1024,
            ):
                record = extract_staged_alert(raw, max_characters=max_body_characters)
                if record.message_key in seen:
                    duplicates += 1
                    continue
                seen.add(record.message_key)
                warnings.update(record.warnings)
                output.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")
                written += 1
        except Exception:
            temporary_output_path.unlink(missing_ok=True)
            raise

    os.replace(temporary_output_path, output_path)
    completed_at = utc_now()
    manifest = IngestionManifest(
        schema_version="ingestion-manifest/v1",
        source_type="mbox",
        source_file=input_path.name,
        source_sha256=sha256_file(input_path),
        source_size_bytes=input_path.stat().st_size,
        parser_version=PARSER_VERSION,
        started_at=started_at.isoformat(),
        completed_at=completed_at.isoformat(),
        parameters={
            "limit": limit,
            "max_message_mb": max_message_mb,
            "max_body_characters": max_body_characters,
        },
        record_counts={
            "records_written": written,
            "duplicate_messages_skipped": duplicates,
        },
        warnings=dict(warnings),
        output_file=output_path.name,
        output_sha256=sha256_file(output_path),
    )
    _write_json(manifest_path, manifest.to_dict())

    return {
        "input_file": input_path.name,
        "output": str(output_path),
        "manifest": str(manifest_path),
        "records_written": written,
        "duplicate_messages_skipped": duplicates,
        "warnings": dict(warnings),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="Inspect aggregate headers only")
    inspect_parser.add_argument("--input", required=True, type=Path)
    inspect_parser.add_argument(
        "--include-subjects",
        action="store_true",
        help="Include subject summaries, which may contain sensitive information",
    )

    extract_parser = subparsers.add_parser("extract", help="Create JSONL staging records")
    extract_parser.add_argument("--input", required=True, type=Path)
    extract_parser.add_argument("--output", required=True, type=Path)
    extract_parser.add_argument("--manifest", type=Path)
    extract_parser.add_argument("--limit", type=int)
    extract_parser.add_argument("--max-message-mb", type=int, default=20)
    extract_parser.add_argument("--max-body-characters", type=int, default=200_000)

    split_parser = subparsers.add_parser(
        "split",
        help="Split staged email alerts into vacancy candidates",
    )
    split_parser.add_argument("--input", required=True, type=Path)
    split_parser.add_argument("--output", required=True, type=Path)
    split_parser.add_argument("--quarantine", required=True, type=Path)
    split_parser.add_argument("--review", required=True, type=Path)
    split_parser.add_argument("--manifest", type=Path)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if not args.input.is_file():
        print(f"Input mailbox does not exist: {args.input}", file=sys.stderr)
        return 2

    try:
        if args.command == "inspect":
            result = inspect_mailbox(args.input, include_subjects=args.include_subjects)
        elif args.command == "extract":
            result = extract_mailbox(
                args.input,
                args.output,
                manifest_path=args.manifest,
                limit=args.limit,
                max_message_mb=args.max_message_mb,
                max_body_characters=args.max_body_characters,
            )
        else:
            result = split_staging_file(
                args.input,
                args.output,
                args.quarantine,
                args.review,
                manifest_path=args.manifest,
            )
    except (OSError, ValueError) as error:
        print(f"Ingestion failed: {error}", file=sys.stderr)
        return 2

    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
