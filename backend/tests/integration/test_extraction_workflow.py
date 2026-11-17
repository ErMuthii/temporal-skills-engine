"""Real PostgreSQL tests; only a new UUID-named synthetic schema is removed."""

import hashlib
import os
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from skillgap.annotation.dataset import CanonicalVacancy, SplitAssignment
from skillgap.annotation.io import write_json, write_jsonl
from skillgap.api.auth import require_admin
from skillgap.api.main import app
from skillgap.core.config import settings
from skillgap.database.base import Base
from skillgap.database.models import ExtractionRun, Vacancy
from skillgap.database.repositories import WorkflowRepository
from skillgap.database.session import get_session
from skillgap.extraction.engine import ModelUnavailable, extract
from skillgap.ingestion.manifest import sha256_file
from skillgap.services.import_vacancies import checked_vacancies, import_verified


def dataset(root: Path, *, partition: str = "development") -> CanonicalVacancy:
    description = "👩🏽‍💻 Develop in Python and PostgreSQL."
    row = CanonicalVacancy(
        vacancy_key="a" * 64,
        source_message_key="b" * 64,
        source_content_hash="c" * 64,
        source_message_index=1,
        source_start_line=1,
        source_end_line=2,
        source_text_hash=hashlib.sha256(description.encode()).hexdigest(),
        partition=partition,
        annotated_at="2026-10-01T10:00:00+00:00",
        observed_at="2025-01-01T09:00:00+00:00",
        posting_date=None,
        posting_date_basis="unknown",
        title="Synthetic developer",
        description_text=description,
        tech_relevance="yes",
        market_scope="kenya",
        market_scope_basis="source_curation",
    )
    write_jsonl(root / "processed/canonical_vacancies.jsonl", [row])
    split = root / "annotations/frozen_alert_split.jsonl"
    write_jsonl(
        split,
        [
            SplitAssignment(
                message_key=row.source_message_key,
                source_content_hash=row.source_content_hash,
                source_message_index=1,
                source_year="2025",
                partition=partition,
            )
        ],
    )
    write_json(split.with_suffix(".jsonl.manifest.json"), {"split_sha256": sha256_file(split)})
    write_json(
        root / "processed/canonical_quality_report.json",
        {
            "canonical_sha256": sha256_file(root / "processed/canonical_vacancies.jsonl"),
            "input_sha256": {"split": sha256_file(split)},
        },
    )
    return row


@pytest_asyncio.fixture
async def factory():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run real PostgreSQL integration tests")
    schema = "test_extraction_" + uuid4().hex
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


@pytest.mark.parametrize("partition", ["holdout"])
def test_holdout_is_rejected_before_database_writes(tmp_path, partition) -> None:
    dataset(tmp_path, partition=partition)
    with pytest.raises(ValueError, match="holdout"):
        checked_vacancies(tmp_path)


def test_checksum_failure(tmp_path) -> None:
    dataset(tmp_path)
    write_json(tmp_path / "processed/canonical_quality_report.json", {})
    with pytest.raises(ValueError, match="checksum"):
        checked_vacancies(tmp_path)


async def test_idempotent_import_and_immutable_predictions(factory, tmp_path) -> None:
    row = dataset(tmp_path)
    async with factory() as session:
        assert (await import_verified(session, tmp_path))["inserted"] == 1
        assert (await import_verified(session, tmp_path))["unchanged"] == 1
        repo = WorkflowRepository(session)
        stored = await repo.vacancy(row.vacancy_key)
        assert stored is not None
        first = await repo.save_run(stored, extract(row.description_text, "dictionary"))
        second = await repo.save_run(stored, extract(row.description_text, "dictionary"))
        assert first["run_id"] != second["run_id"]
        assert len(await repo.runs(row.vacancy_key)) == 2
        assert first["mentions"][0]["surface"] == "Python"
        assert stored.canonical["posting_date"] is None
        bad = extract("different Python source", "dictionary")
        with pytest.raises(ValueError, match="source"):
            await repo.save_run(stored, bad)


async def test_import_conflict_rolls_back_and_preserves_old_records(factory, tmp_path) -> None:
    row = dataset(tmp_path)
    async with factory() as session:
        await import_verified(session, tmp_path)
        stored = await session.get(Vacancy, row.vacancy_key)
        stored.title = "Existing protected title"
        stored.canonical = {**stored.canonical, "title": stored.title}
        await session.commit()
        with pytest.raises(ValueError, match="changed"):
            await import_verified(session, tmp_path)
        assert (await session.get(Vacancy, row.vacancy_key)).title == "Existing protected title"


async def test_http_import_extract_history_and_model_failure(
    factory, tmp_path, monkeypatch
) -> None:
    row = dataset(tmp_path)
    async with factory() as session:
        await import_verified(session, tmp_path)

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[require_admin] = lambda: "synthetic-admin"
    monkeypatch.setattr(settings, "extraction_workflow_enabled", True)
    monkeypatch.setattr(settings, "environment", "development")
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            base = "/api/v1/workflow/vacancies"
            response = await client.get(base)
            assert len(response.json()["items"]) == 1
            response = await client.post(
                f"{base}/{row.vacancy_key}/runs", json={"method": "dictionary"}
            )
            assert response.status_code == 201
            assert len(response.json()["mentions"]) == 2
            assert (await client.get(f"{base}/{row.vacancy_key}/runs")).json()["items"]
            assert (
                await client.post(f"{base}/{row.vacancy_key}/runs", json={"threshold": 1})
            ).status_code == 422
            assert (await client.post(f"{base}/missing/runs", json={})).status_code == 404

            def unavailable(*args, **kwargs):
                raise ModelUnavailable("Synthetic model failure")

            monkeypatch.setattr("skillgap.services.extraction.extract", unavailable)
            assert (
                await client.post(f"{base}/{row.vacancy_key}/runs", json={"method": "gliner"})
            ).status_code == 503
            async with factory() as session:
                assert await session.scalar(select(func.count()).select_from(ExtractionRun)) == 1
            monkeypatch.setattr(settings, "environment", "production")
            assert (await client.get(base)).status_code == 404
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(require_admin, None)
