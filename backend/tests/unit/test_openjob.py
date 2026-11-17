"""Synthetic schema variants, malformed inputs and pilot safeguards."""

import json
from datetime import date
from pathlib import Path

import pytest

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import OPENJOB_REPO, OPENJOB_REVISION, digest_json, load_corpus
from skillgap.market.openjob import (
    adapt_row,
    audit_coverage,
    freeze_openjob,
    json_object,
    schema_family,
)
from skillgap.market.openjob_sources import (
    PLAN_VERSION,
    build_plan,
    fetch_plan,
    file_path,
    load_plan,
    safe_path,
)

TEXT = "Build robust services using Python and PostgreSQL. " * 8


def test_nested_json_strings_and_null_are_decoded_without_syntax_repair():
    payload = {"description_plain": TEXT, "title": "Synthetic"}
    assert json_object(json.dumps(json.dumps(payload))) == (payload, False)
    assert json_object("null") == ({}, False)
    assert json_object("[1, 2]") == ({}, True)
    assert json_object("{broken}") == ({}, True)


def raw_row(**changes):
    return {
        "posting_id": "synthetic:employer/123",
        "lifecycle_id": "synthetic:employer/123:1",
        "lifecycle_sequence": 1,
        "company_id": 23,
        "title": "Software Engineer",
        "description_plain": TEXT,
        "posted_at": "2026-05-15T09:00:00Z",
        "first_seen_at": "2026-05-16T09:00:00Z",
        "event_time": "2026-06-15T12:00:00Z",
        "event_type": "active_update",
        "schema_version": "2.0.0",
        "country": "Remote",
        "apply_url": "https://example.com/job",
        **changes,
    }


def entry(**changes):
    return {"partition_date": "2026-06-15", "kind": "changes", "variant": "full", **changes}


def plan(**changes):
    return {"active_as_of": "2026-10-13T13:00:00Z", **changes}


def test_legacy_normalized_and_raw_html_recovery():
    raw = raw_row()
    raw.pop("posting_id")
    raw.pop("lifecycle_id")
    raw.pop("lifecycle_sequence")
    raw.pop("description_plain")
    raw.update(
        id="synthetic:employer/123",
        record_quality="legacy_status_change",
        job_model_json=json.dumps({"description_plain": TEXT}),
    )
    row = adapt_row(raw, entry(), plan())
    assert row.description == TEXT.strip()
    assert row.lifecycle_quality == "legacy_unresolved"
    assert row.country is None
    assert row.rejection() is None
    raw["job_model_json"] = "broken JSON"
    raw["entire_json"] = json.dumps({"content": "<script>SECRET</script><p>" + TEXT + "</p>"})
    row = adapt_row(raw, entry(), plan())
    assert row.description_field == "source_payload.content"
    assert "SECRET" not in row.description
    assert "invalid_normalized_json" in row.issues
    assert row.usable_text


def test_modern_full_payload_and_minimal_plain_text_are_equivalent():
    minimal = adapt_row(raw_row(), entry(variant="minimal"), plan())
    full_raw = raw_row(description_plain=None)
    full_raw["normalized_payload"] = json.dumps({"description_plain": TEXT})
    full_raw["source_payload"] = "{}"
    full = adapt_row(full_raw, entry(), plan())
    assert full.description == minimal.description
    assert full.lifecycle_id == minimal.lifecycle_id
    assert full.posted_at == minimal.posted_at
    assert full.lifecycle_quality == "explicit"
    assert schema_family(set(full_raw), {"2.0.0"}) == "dated_events"
    assert schema_family(set(full_raw), {"1.0.0"}) == "dated_events"


@pytest.mark.parametrize("value", [None, "bad", "0026-05-01", "2030-01-01", "2026-06-16"])
def test_dates_are_not_imputed_from_observation(value):
    row = adapt_row(raw_row(posted_at=value), entry(), plan())
    assert row.posted_at is None
    assert row.observed_at is not None
    assert row.rejection() == "missing_invalid_or_future_posted_at"


def test_unknown_schema_and_wrong_lifecycle_fail_safely():
    with pytest.raises(ValueError, match="Unsupported"):
        schema_family(set(raw_row()), {"3.0.0"})
    with pytest.raises(ValueError, match="Unknown"):
        schema_family({"title", "description"}, set())
    row = adapt_row(raw_row(lifecycle_id="different:99"), entry(), plan())
    assert row.rejection() == "lifecycle_mismatch"
    row = adapt_row(raw_row(description_plain="", skills=["Python"]), entry(), plan())
    assert not row.usable_text  # Supplier skills never substitute for source text.


def frozen_inputs(tmp_path: Path, datasets=None):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    datasets = datasets or [("full", [raw_row()]), ("minimal", [raw_row(description_plain="")])]
    acquisition = {
        "version": PLAN_VERSION,
        "repository": OPENJOB_REPO,
        "revision": OPENJOB_REVISION,
        "active_as_of": "2026-10-13T13:00:00Z",
        "scope": "synthetic sampled pilot",
        "dates": ["2026-06-15"],
        "files": [],
    }
    for variant, rows in datasets:
        item = entry(variant=variant, path=f"data/changes/{variant}/date=2026-06-15/p0.parquet")
        path = file_path(tmp_path, acquisition, item)
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), path)
        item.update(bytes=path.stat().st_size, sha256=sha256_file(path))
        acquisition["files"].append(item)
    acquisition["total_bytes"] = sum(item["bytes"] for item in acquisition["files"])
    acquisition["plan_id"] = digest_json(acquisition)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(acquisition))
    return path


def test_audit_reports_missing_text_and_paired_recovery(tmp_path):
    path = frozen_inputs(tmp_path)
    report = json.loads(audit_coverage(tmp_path, path).read_text())
    assert report["files"][0]["eligible_rows"] == 1
    assert report["files"][1]["usable_descriptions"] == 0
    assert report["paired_description_recovery"][0]["full_only_usable_technical_ids"] == 1
    assert report["files"][1]["row_rejections"]["missing_short_or_oversize_description"] == 1


def test_freeze_deduplicates_versions_preserves_reopens_and_provenance(tmp_path):
    rows = [
        raw_row(description_plain=TEXT + "\u2028Unicode line separator\u2029"),
        raw_row(event_time="2026-06-15T15:00:00Z"),
        raw_row(
            lifecycle_id="synthetic:employer/123:2",
            lifecycle_sequence=2,
            description_plain=TEXT,
            posted_at="2026-06-05T12:00:00Z",
        ),
    ]
    path = frozen_inputs(tmp_path, [("full", rows)])
    with pytest.raises(ValueError, match="allow-sampled"):
        freeze_openjob(tmp_path, path, start=date(2026, 5, 1), end=date(2026, 7, 1))
    output = freeze_openjob(
        tmp_path, path, start=date(2026, 5, 1), end=date(2026, 7, 1), allow_sampled=True
    )
    manifest, records = load_corpus(output)
    assert len(records) == 2
    assert records[0].source_metadata["observed_versions"] == 2
    assert records[0].source_metadata["lifecycle_quality"] == "explicit"
    assert "\u2028" in records[0].description_text
    assert manifest["exclusions"]["duplicate_lifecycle_or_event_version"] == 1
    assert (
        freeze_openjob(
            tmp_path, path, start=date(2026, 5, 1), end=date(2026, 7, 1), allow_sampled=True
        )
        == output
    )
    assert not (output.parent / "selected.json").exists()
    with pytest.raises(ValueError, match="incomplete"):
        freeze_openjob(
            tmp_path, path, start=date(2026, 5, 1), end=date(2026, 11, 1), allow_sampled=True
        )


def test_corrupt_file_or_plan_and_download_budget_are_rejected(tmp_path):
    path = frozen_inputs(tmp_path)
    with pytest.raises(ValueError, match="bounds"):
        fetch_plan(tmp_path, path, max_bytes=1)
    acquisition = load_plan(path)
    raw = file_path(tmp_path, acquisition, acquisition["files"][0])
    raw.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        audit_coverage(tmp_path, path)
    acquisition["revision"] = "f" * 40
    path.write_text(json.dumps(acquisition))
    with pytest.raises(ValueError, match="identity"):
        load_plan(path)
    with pytest.raises(ValueError, match="Unsafe"):
        safe_path("data/../../private.parquet")


def test_acquisition_plan_pins_pairs_and_labels_partial_shards():
    inventory = []
    manifest = {"active": {"as_of": "2026-10-13T13:00:00Z"}}
    for variant in ("full", "minimal"):
        for suffix in ("p0", "p1"):
            inventory.append(
                {
                    "rfilename": f"data/changes/{variant}/date=2026-06-15/{suffix}.parquet",
                    "size": 12,
                    "lfs": {"sha256": "a" * 64},
                }
            )
        active = f"data/active/{variant}/current/shard_0000.parquet"
        inventory.append({"rfilename": active, "size": 12, "lfs": {"sha256": "a" * 64}})
        manifest["active"][variant] = {
            "shards": {"0": {"path": active, "bytes": 12, "sha256": "a" * 64}}
        }
    result = build_plan({"sha": OPENJOB_REVISION, "siblings": inventory}, manifest)
    assert len(result["files"]) == 4
    assert result["files"][0]["available_full_files"] == 2
    assert result["files"][0]["selected_full_files"] == 1
    assert result["total_bytes"] == 48
    with pytest.raises(ValueError, match="absent"):
        build_plan(
            {"sha": OPENJOB_REVISION, "siblings": inventory}, manifest, dates=[date(2026, 5, 1)]
        )
