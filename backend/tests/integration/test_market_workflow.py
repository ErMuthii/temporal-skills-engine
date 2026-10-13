"""Real PostgreSQL import → inference → trend/evidence API on synthetic posts."""

import hashlib
import json
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from skillgap.api.main import app
from skillgap.database.base import Base
from skillgap.database.models import MarketExtraction, MarketPosting, MarketSkillEvidence
from skillgap.database.session import get_session
from skillgap.market.corpus import PostingRecord, digest_json
from skillgap.market.service import batch_extract, import_corpus
from skillgap.market.statistics import skill_evidence, trend_report


@pytest_asyncio.fixture
async def market_factory():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL for PostgreSQL integration tests")
    schema = "test_market_" + uuid4().hex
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


def synthetic_corpus(tmp_path):
    records = []
    for index in range(4):
        description = (
            f"Synthetic posting {index}. Python and Python are used. "
            if index != 1
            else "Synthetic role without any explicit skill names. "
        ) + "Build reliable services with our collaborative engineering team. " * 5
        records.append(
            PostingRecord(
                posting_key=digest_json(["synthetic", index]),
                source="synthetic",
                source_job_id=str(index),
                source_url="https://example.com/job",
                title="Software Engineer",
                company="Synthetic",
                description_text=description,
                text_sha256=hashlib.sha256(description.encode()).hexdigest(),
                row_sha256="b" * 64,
                posted_at=datetime(2025, 1 if index < 2 else 2, 5, tzinfo=UTC),
                observed_at=None,
                country="United States" if index < 2 else None,
                role_family="software_engineering",
            )
        )
    lines = "".join(row.model_dump_json() + "\n" for row in records)
    identity = {
        "postings_sha256": hashlib.sha256(lines.encode()).hexdigest(),
        "archive_sha256": "a" * 64,
        "parameters": {"start": "2025-01-01", "end_exclusive": "2025-03-01"},
    }
    corpus_id = digest_json(identity)
    path = tmp_path / corpus_id
    path.mkdir()
    (path / "postings.jsonl").write_text(lines)
    manifest = {
        **identity,
        "corpus_id": corpus_id,
        "posting_count": 4,
        "created_at": datetime.now(UTC).isoformat(),
        "source_url": "https://example.com/dataset",
        "source_version": "synthetic",
        "limitations": ["Synthetic fixture"],
    }
    (path / "manifest.json").write_text(json.dumps(manifest))
    return path, corpus_id


async def test_import_resume_unique_statistics_evidence_and_filters(market_factory, tmp_path):
    path, corpus_id = synthetic_corpus(tmp_path)
    async with market_factory() as session:
        assert (await import_corpus(session, path))["inserted"] == 4
        assert (await import_corpus(session, path))["unchanged"] == 4
        pilot = await batch_extract(session, corpus_id, "dictionary", limit=1)
        assert pilot["status"] == "partial"
        partial = await trend_report(session, pilot["batch_id"])
        assert partial["processed_postings"] == 1
        assert any(row["state"] == "partial" for row in partial["periods"])
        await session.commit()
        completed = await batch_extract(session, corpus_id, "dictionary")
        assert completed["completed_postings"] == 4
        assert completed["status"] == "completed"
        assert (await batch_extract(session, corpus_id, "dictionary"))[
            "processed_this_invocation"
        ] == 0
        report = await trend_report(session, completed["batch_id"], minimum_sample=2)
        python = next(row for row in report["skills"] if row["name"] == "Python")
        assert python["periods"][0]["share_pct"] == 50
        assert python["periods"][1]["share_pct"] == 100
        assert python["periods"][1]["change_percentage_points"] == 50
        examples = await skill_evidence(session, completed["batch_id"], python["skill_id"])
        assert len(examples) == 3
        assert examples[0]["surface"] == "Python"
        known = await trend_report(session, completed["batch_id"], country="United States")
        assert known["total_postings"] == 2
        assert await session.scalar(select(func.count()).select_from(MarketExtraction)) == 4
        assert await session.scalar(select(func.count()).select_from(MarketSkillEvidence)) == 6

    async def override():
        async with market_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            base = "/api/v1/market"
            assert (await client.get(f"{base}/corpora")).status_code == 200
            facets = (await client.get(f"{base}/corpora/{corpus_id}/facets")).json()
            assert len(facets["countries"]) == 2
            assert (
                await client.get(
                    f"{base}/batches/{completed['batch_id']}/trends?role=software_engineering"
                )
            ).json()["total_postings"] == 4
            assert (await client.get(f"{base}/batches/missing/trends")).status_code == 404
            assert (
                await client.get(f"{base}/batches/{completed['batch_id']}/trends?role=invalid")
            ).status_code == 422
            evidence_url = (
                f"{base}/batches/{completed['batch_id']}/skills/{python['skill_id']}/evidence"
            )
            assert len((await client.get(evidence_url + "?period=2025-02")).json()["items"]) == 2
            assert (await client.get(evidence_url + "?period=2025-13")).status_code == 422
    finally:
        app.dependency_overrides.pop(get_session, None)


@pytest.mark.parametrize(
    ("field", "edited"),
    [("description_text", "Existing edited content"), ("country", "Edited country")],
)
async def test_database_conflicts_preserve_existing_public_postings(
    market_factory, tmp_path, field, edited
):
    path, corpus_id = synthetic_corpus(tmp_path)
    async with market_factory() as session:
        await import_corpus(session, path)
        row = await session.scalar(
            select(MarketPosting).where(MarketPosting.corpus_id == corpus_id)
        )
        setattr(row, field, edited)
        posting_key = row.posting_key
        await session.commit()
        with pytest.raises(ValueError, match="changed"):
            await import_corpus(session, path)
        assert getattr(await session.get(MarketPosting, (corpus_id, posting_key)), field) == edited


async def test_openjob_schema_freeze_import_and_inference(market_factory, tmp_path):
    """The new adapter feeds the existing PostgreSQL workflow without schema changes."""
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    from datetime import date

    from skillgap.ingestion.manifest import sha256_file
    from skillgap.market.corpus import OPENJOB_REPO, OPENJOB_REVISION
    from skillgap.market.openjob import freeze_openjob
    from skillgap.market.openjob_sources import PLAN_VERSION, file_path

    acquisition = {
        "version": PLAN_VERSION,
        "repository": OPENJOB_REPO,
        "revision": OPENJOB_REVISION,
        "active_as_of": "2026-10-13T13:00:00Z",
        "scope": "synthetic sampled pilot",
        "dates": ["2026-06-15"],
    }
    entry = {
        "path": "data/changes/full/date=2026-06-15/synthetic.parquet",
        "kind": "changes",
        "variant": "full",
        "partition_date": "2026-06-15",
    }
    path = file_path(tmp_path, acquisition, entry)
    path.parent.mkdir(parents=True)
    text_value = "Use Python to build reliable software services. " * 8
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "posting_id": "synthetic:company/12",
                    "lifecycle_id": "synthetic:company/12:1",
                    "lifecycle_sequence": 1,
                    "company_id": 9,
                    "title": "Software Engineer",
                    "posted_at": "2026-05-15T10:00:00Z",
                    "event_time": "2026-06-15T10:00:00Z",
                    "first_seen_at": "2026-05-16T10:00:00Z",
                    "last_seen_at": "2026-06-15T10:00:00Z",
                    "apply_url": "https://example.com/job",
                    "schema_version": "1.0.0",
                    "event_type": "active_update",
                    "normalized_payload": json.dumps({"description_plain": text_value}),
                    "source_payload": "{}",
                }
            ]
        ),
        path,
    )
    entry.update(bytes=path.stat().st_size, sha256=sha256_file(path))
    acquisition.update(files=[entry], total_bytes=entry["bytes"])
    acquisition["plan_id"] = digest_json(acquisition)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(acquisition))
    corpus_path = freeze_openjob(
        tmp_path, plan_path, start=date(2026, 5, 1), end=date(2026, 7, 1), allow_sampled=True
    )
    async with market_factory() as session:
        assert (await import_corpus(session, corpus_path))["inserted"] == 1
        assert (await import_corpus(session, corpus_path))["unchanged"] == 1
        row = await session.scalar(select(MarketPosting))
        assert row.provenance["source_metadata"]["schema_version"] == "1.0.0"
        assert row.provenance["source_metadata"]["file_sha256"] == entry["sha256"]
        await session.commit()
        result = await batch_extract(session, row.corpus_id, "dictionary")
        assert result["completed_postings"] == 1
        assert result["status"] == "completed"
        report = await trend_report(session, result["batch_id"])
        assert report["total_postings"] == 1
        assert any(skill["name"] == "Python" for skill in report["skills"])
