"""Frozen cloud evidence reaches PostgreSQL without local model inference."""

import gzip
import hashlib
import json
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from skillgap.database.base import Base
from skillgap.extraction.engine import extract
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import PostingRecord, digest_json
from skillgap.market.service import import_corpus
from skillgap.market.sidecar import import_cloud_sidecar, validate_sidecar
from skillgap.market.statistics import trend_report


@pytest_asyncio.fixture
async def market_factory():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL for PostgreSQL integration tests")
    schema = "test_cloud_sidecar_" + uuid4().hex
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = engine.execution_options(schema_translate_map={None: schema})
    async with isolated.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield async_sessionmaker(isolated, expire_on_commit=False)
    finally:
        async with engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()


def synthetic_cloud_corpus(tmp_path):
    records = []
    for index, description in enumerate(
        (
            "Build Python services and use Python for automation. " * 6,
            "Build reliable services with a collaborative engineering team. " * 6,
        )
    ):
        records.append(
            PostingRecord(
                posting_key=digest_json(["synthetic-cloud", index]),
                source="synthetic-cloud",
                source_job_id=str(index),
                source_url="https://example.com/job",
                title="Software Engineer",
                company="Synthetic",
                description_text=description,
                text_sha256=hashlib.sha256(description.encode()).hexdigest(),
                row_sha256="a" * 64,
                posted_at=datetime(2026, 6, index + 1, tzinfo=UTC),
                observed_at=None,
                country=None,
                role_family="software_engineering",
            )
        )
    posting_lines = "".join(row.model_dump_json() + "\n" for row in records)
    identity = {
        "postings_sha256": hashlib.sha256(posting_lines.encode()).hexdigest(),
        "archive_sha256": "b" * 64,
        "parameters": {
            "start": "2026-06-01",
            "end_exclusive": "2026-07-01",
            "run_id": "c" * 64,
        },
    }
    corpus_id = digest_json(identity)
    path = tmp_path / corpus_id
    path.mkdir()
    (path / "postings.jsonl").write_text(posting_lines)
    sidecar_rows = []
    for row in records:
        result = extract(row.description_text, "dictionary").model_dump(
            mode="json", exclude={"latency_ms"}
        )
        sidecar_rows.append({"posting_key": row.posting_key, "extraction": result})
    sidecar = path / "extractions.jsonl.gz"
    with (
        sidecar.open("wb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as compressed,
    ):
        for item in sidecar_rows:
            compressed.write((json.dumps(item) + "\n").encode())
    manifest = {
        **identity,
        "corpus_id": corpus_id,
        "created_at": datetime.now(UTC).isoformat(),
        "source_complete": True,
        "posting_count": len(records),
        "mention_count": sum(len(item["extraction"]["mentions"]) for item in sidecar_rows),
        "extractions_sha256": sha256_file(sidecar),
        "source_url": "https://example.com/synthetic",
        "source_version": "synthetic",
        "limitations": ["Synthetic fixture"],
    }
    (path / "manifest.json").write_text(json.dumps(manifest))
    return path


async def test_cloud_sidecar_import_is_idempotent_and_reports_zero_skill_rows(
    market_factory, tmp_path
):
    path = synthetic_cloud_corpus(tmp_path)
    async with market_factory() as session:
        await import_corpus(session, path)
        imported = await import_cloud_sidecar(session, path, chunk_size=1)
        assert imported["inserted"] == 2
        assert imported["status"] == "completed"
        assert (await import_cloud_sidecar(session, path, chunk_size=1))["unchanged"] == 2
        report = await trend_report(session, imported["batch_id"], minimum_sample=1)
        assert report["total_postings"] == 2
        assert report["processed_postings"] == 2
        python = next(row for row in report["skills"] if row["name"] == "Python")
        assert python["periods"][0]["postings_mentioning_skill"] == 1
        assert python["periods"][0]["share_pct"] == 50


def test_sidecar_checksum_fails_closed(tmp_path):
    path = synthetic_cloud_corpus(tmp_path)
    with (path / "extractions.jsonl.gz").open("ab") as handle:
        handle.write(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        validate_sidecar(path)
