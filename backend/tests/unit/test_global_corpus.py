"""Synthetic public-source fixtures only; real descriptions never enter Git."""

import csv
import io
import json
import zipfile
from datetime import UTC, date, datetime

import pytest

from skillgap.market.corpus import (
    KAGGLE_CSV,
    audit_kaggle,
    freeze_corpus,
    load_corpus,
    parse_timestamp,
    role_family,
)


def archive(tmp_path, rows):
    path = tmp_path / "dataset.zip"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr(KAGGLE_CSV, buffer.getvalue())
    return path


def synthetic_row(index, month=1, **changes):
    return {
        "title": "Software Engineer",
        "company": "Synthetic employer",
        "description": f"Synthetic role {index}. We are hiring a software engineer. "
        + "Use Python to build tested applications. " * 7,
        "source": "hnhiring",
        "source_job_id": str(index),
        "job_url": f"https://news.ycombinator.com/item?id={index}",
        "posted_at": f"2025-{month:02}-05T11:00:00Z",
        "curated_at": "2026-07-21T00:00:00Z",
        "country_normalized": "Unknown",
        **changes,
    }


def test_dates_preserve_timezone_and_handle_milliseconds():
    assert parse_timestamp("2025-01-01T22:00:00-04:00") == datetime(2025, 1, 2, 2, tzinfo=UTC)
    assert parse_timestamp("1735689600000") == datetime(2025, 1, 1, tzinfo=UTC)
    assert parse_timestamp("0026-02-20") is None
    assert parse_timestamp("bad") is None
    assert role_family("Chattanooga, TN") is None
    assert role_family("Senior Data Scientist") == "data_ai"


def test_freeze_excludes_seekers_mixed_sources_and_duplicates(tmp_path):
    rows = [
        synthetic_row(month * 100 + index, month) for month in range(1, 7) for index in range(31)
    ]
    rows += [
        synthetic_row(900, source="themuse"),
        synthetic_row(
            901, description="I am seeking a job. " + "Synthetic personal skills Python. " * 10
        ),
        synthetic_row(902, title="Fully remote"),
        {**rows[0], "source_job_id": "903", "description": "  " + rows[0]["description"] + "  "},
    ]
    raw = archive(tmp_path, rows)
    snapshot = freeze_corpus(
        raw, tmp_path / "snapshots", start=date(2025, 1, 1), end=date(2025, 7, 1)
    )
    manifest, records = load_corpus(snapshot)
    assert len(records) == 186
    assert manifest["exclusions"]["duplicate_id_or_normalized_text"] == 1
    assert manifest["exclusions"]["jobseeker_cues"] == 1
    assert records[0].country is None
    assert records[0].posted_at < records[0].observed_at
    before = (snapshot / "manifest.json").read_bytes()
    assert (
        freeze_corpus(raw, tmp_path / "snapshots", start=date(2025, 1, 1), end=date(2025, 7, 1))
        == snapshot
    )
    assert (snapshot / "manifest.json").read_bytes() == before
    with (snapshot / "postings.jsonl").open("a") as handle:
        handle.write("{}\n")
    with pytest.raises(ValueError, match="checksum"):
        load_corpus(snapshot)


def test_bad_bounds_and_inadequate_coverage_are_rejected(tmp_path):
    raw = archive(tmp_path, [synthetic_row(1)])
    with pytest.raises(ValueError, match="six usable months"):
        freeze_corpus(raw, tmp_path / "snapshots", start=date(2025, 1, 1), end=date(2025, 7, 1))
    with pytest.raises(ValueError, match="full months"):
        freeze_corpus(raw, tmp_path / "snapshots", start=date(2026, 7, 1), end=date(2026, 8, 1))
    report = audit_kaggle(raw)
    assert report["valid_dates"] == 1
    assert report["country_unknown"] == 1
    assert json.dumps(report)
