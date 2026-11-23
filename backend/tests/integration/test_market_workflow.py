"""Real PostgreSQL import → inference → trend/evidence API on synthetic posts."""

import gzip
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

from skillgap.api.auth import require_admin, require_user
from skillgap.api.main import app
from skillgap.api.routes import vocabulary
from skillgap.database.base import Base
from skillgap.database.models import (
    MarketCandidateDecision,
    MarketExtraction,
    MarketPathwayModel,
    MarketPosting,
    MarketPostingSkillSet,
    MarketSkillEvidence,
)
from skillgap.database.session import get_session
from skillgap.market.cooccurrence import ensure_pairs, load_pairs
from skillgap.market.corpus import PostingRecord, digest_json
from skillgap.market.eval_export import export_predictions
from skillgap.market.gap import build_gap, posting_match
from skillgap.market.nearest import nearest_targets
from skillgap.market.pathway_model import MODEL_VERSION, build_pathway_model, train
from skillgap.market.role_store import (
    ensure_role_profiles,
    role_catalogue,
    role_trend,
    store_roles,
)
from skillgap.market.service import batch_extract, import_corpus
from skillgap.market.skill_sets import ensure_skill_sets
from skillgap.market.statistics import skill_evidence, trend_report, warm_pathway_reports
from skillgap.market.usage_store import build_usage_clusters, skill_usage
from skillgap.market.vocabulary_store import batch_vocabulary
from skillgap.taxonomy.wikidata_store import broader_map, load_relations, skill_graph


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


def synthetic_corpus(tmp_path, descriptions=None):
    records = []
    for index in range(len(descriptions) if descriptions is not None else 4):
        description = (
            f"Synthetic posting {index}. Python and Python are used. "
            if index != 1
            else "Synthetic role without any explicit skill names. "
        ) + "Build reliable services with our collaborative engineering team. " * 5
        if descriptions is not None:
            description = descriptions[index] + " " + description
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
        "posting_count": len(records),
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
        sample_dir = tmp_path / "heldout"
        sample_dir.mkdir()
        sample_rows = [
            json.loads(line) for line in (path / "postings.jsonl").read_text().splitlines()
        ]
        sample_text = "".join(json.dumps(row) + "\n" for row in sample_rows)
        (sample_dir / "sample.jsonl").write_text(sample_text)
        (sample_dir / "manifest.json").write_text(json.dumps({
            "sample_id": "c" * 64,
            "corpus_id": corpus_id,
            "sample_count": len(sample_rows),
            "sample_sha256": hashlib.sha256(sample_text.encode()).hexdigest(),
            "heldout_posting_keys": [row["posting_key"] for row in sample_rows],
        }))
        evaluation_export = await export_predictions(session, sample_dir, completed["batch_id"])
        assert evaluation_export["postings"] == 4
        assert evaluation_export["zero_prediction_postings"] == 1
        assert evaluation_export == await export_predictions(
            session, sample_dir, completed["batch_id"]
        )
        assert (await batch_extract(session, corpus_id, "dictionary"))[
            "processed_this_invocation"
        ] == 0
        report = await trend_report(session, completed["batch_id"], minimum_sample=2)
        assert sum(
            period["postings_without_tracked_skills"] for period in report["periods"]
        ) == 1
        assert all(period["without_tracked_skills_pct"] is not None for period in report["periods"])
        python = next(row for row in report["skills"] if row["name"] == "Python")
        assert python["periods"][0]["share_pct"] == 50
        assert python["periods"][1]["share_pct"] == 100
        assert python["periods"][1]["change_percentage_points"] == 50
        assert await warm_pathway_reports(
            session, completed["batch_id"], minimum_sample=2
        ) == ["software_engineering"]
        # Extraction stores its exact vocabulary, so CVs are matched the same way.
        vocabulary = await batch_vocabulary(session, completed["batch_id"])
        assert vocabulary.version == report["extraction_config"]["taxonomy_version"]
        # Skill sets cover every processed posting, including the one with no tracked skill.
        assert await ensure_skill_sets(session, completed["batch_id"]) == 4
        assert await ensure_skill_sets(session, completed["batch_id"]) == 4
        # Each synthetic posting names one tracked skill, so there are no pairs to count.
        assert await ensure_pairs(session, completed["batch_id"]) == 0
        assert await load_pairs(session, completed["batch_id"], "software_engineering") == {}
        # Roles: every synthetic title is "Software Engineer", placed by the title rules.
        roles = await store_roles(session, corpus_id, None, None)
        assert roles["by_role"] == {"software_engineer": 4}
        assert roles["by_method"] == {"rule": 4}
        with pytest.raises(ValueError, match="already stored"):
            await store_roles(session, corpus_id, None, None)
        assert await ensure_role_profiles(session, completed["batch_id"]) == roles["role_version"]
        role_report = await role_trend(session, completed["batch_id"], "software_engineer")
        assert role_report["total_postings"] == 4
        assert next(row for row in role_report["skills"] if row["name"] == "Python")[
            "unique_postings"] == 3
        catalogue = await role_catalogue(session, completed["batch_id"])
        engineer = next(row for row in catalogue["roles"] if row["role_id"] == "software_engineer")
        assert engineer["postings"] == 4 and engineer["has_profile"] is False
        with pytest.raises(ValueError, match="fewer than 100"):
            await build_gap(session, completed["batch_id"], role="software_engineering",
                            country=None, kind="all", known_ids=[],
                            target_role="software_engineer")
        python_id = next(row["skill_id"] for row in report["skills"] if row["name"] == "Python")
        match = await posting_match(
            session, completed["batch_id"], corpus_id, "software_engineering", None,
            [python_id], {python_id: "Python"},
        )
        assert match["postings_with_tracked_skills"] == 3
        assert [row["postings"] for row in match["thresholds"]] == [3, 3, 3]
        assert match["examples"] == []  # each posting names fewer than three skills
        scoped = await posting_match(
            session, completed["batch_id"], corpus_id, "software_engineering", "Unknown",
            [], {},
        )
        assert scoped["postings_with_tracked_skills"] == 2
        assert [row["postings"] for row in scoped["thresholds"]] == [0, 0, 0]
        pathway_report = await trend_report(
            session, completed["batch_id"], role="software_engineering", minimum_sample=2
        )
        assert pathway_report["total_postings"] == report["total_postings"]
        assert pathway_report["skills"] == report["skills"]
        examples = await skill_evidence(session, completed["batch_id"], python["skill_id"])
        assert len(examples) == 3
        assert examples[0]["surface"] == "Python"
        limited = await skill_evidence(session, completed["batch_id"], python["skill_id"], limit=1)
        assert len(limited) == 1
        known = await trend_report(session, completed["batch_id"], country="United States")
        assert known["total_postings"] == 2
        assert await session.scalar(select(func.count()).select_from(MarketExtraction)) == 4
        assert await session.scalar(select(func.count()).select_from(MarketSkillEvidence)) == 6
        # Usage clusters: too few sentences to group, but built once and read back with
        # excerpts rebuilt from the posting text.
        built = await build_usage_clusters(
            session, completed["batch_id"], lambda texts: [[1.0, 0.0]] * len(texts), "test",
            minimum_sample=2,
        )
        assert built["built"] and built["skill_rows"] == 2  # all pathways + software
        again = await build_usage_clusters(
            session, completed["batch_id"], lambda texts: [], "test", minimum_sample=2
        )
        assert again["built"] is False
        usage = await skill_usage(session, completed["batch_id"], python_id, role=None)
        # The three postings share one identical sentence, so de-duplication keeps one.
        assert usage["state"] == "too_few" and usage["sentences_used"] == 1
        example = usage["clusters"][0]["examples"][0]
        offset = example["start_char"] - example["excerpt_start_char"]
        assert example["excerpt"][offset:offset + 6] == "Python"
        missing = await skill_usage(session, completed["batch_id"], "skill:none", role=None)
        assert missing["state"] == "not_in_top"
        # Pathway classifier: four postings are too few to train on; a stored model is served.
        assert (await nearest_targets(session, completed["batch_id"], [python_id]))[
            "classifier"] == {"state": "not_built"}
        with pytest.raises(ValueError, match="both sides"):
            await build_pathway_model(session, completed["batch_id"])
        fitted = train([
            (hashlib.sha256(str(n).encode()).hexdigest(),
             "data_ai" if n % 2 else "infrastructure",
             [python_id] if n % 2 else ["skill:kubernetes"])
            for n in range(60)
        ])
        session.add(MarketPathwayModel(
            batch_id=completed["batch_id"], model_version=MODEL_VERSION,
            families=fitted["families"], features=fitted["features"],
            coefficients=fitted["coefficients"], intercepts=fitted["intercepts"],
            train_postings=fitted["train_postings"], test_postings=fitted["test_postings"],
            metrics=fitted["metrics"], params=fitted["params"], trained_at=datetime.now(UTC),
        ))
        await session.commit()
        served = (await nearest_targets(session, completed["batch_id"], [python_id]))[
            "classifier"]
        assert served["state"] == "ready"
        assert served["pathways"][0]["family"] == "data_ai"
        assert served["pathways"][0]["supporting"][0]["skill_id"] == python_id
        # Wikidata relations: a stored link set gives the gap report its broader-skill map.
        link_dir = tmp_path / "links"
        link_dir.mkdir()
        taxonomy_version = report["extraction_config"]["taxonomy_version"]
        (link_dir / "manifest.json").write_text(json.dumps({
            "relation_version": "wikidata-links/v3-test", "taxonomy_version": taxonomy_version,
            "snapshot_id": "s" * 64, "retrieved_at": "2026-10-25T00:00:00+00:00",
            "classes_sha256": "c" * 64, "overrides_sha256": "none",
            "linker_version": "wikidata-links/v3", "counts": {"linked": 2, "relations": 1},
        }))
        link = {"status": "linked", "qid": "Q1", "wikidata_label": "x", "description": "y",
                "basis": "label", "kind_hint": None, "type_qids": [], "candidates": []}
        (link_dir / "links.json").write_text(json.dumps(
            {python_id: link, "skill:sql": {**link, "qid": "Q2"}}
        ))
        (link_dir / "relations.json").write_text(json.dumps([{
            "source": python_id, "target": "skill:sql", "relation": "broader", "hops": 1,
            "basis": "class map", "via": [{"property": "P31", "qid": "Q2", "label": "x"}],
        }]))
        loaded = await load_relations(session, link_dir)
        assert loaded["loaded"] is True
        assert (await load_relations(session, link_dir))["loaded"] is False
        provenance, narrower = await broader_map(session, taxonomy_version)
        assert provenance["relation_version"] == "wikidata-links/v3-test"
        assert narrower == {"skill:sql": [python_id]}
        graph = await skill_graph(session, taxonomy_version)
        assert len(graph["nodes"]) == 2 and graph["edges"][0]["target"] == "skill:sql"

    async def override():
        async with market_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[require_user] = lambda: "synthetic-user"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            base = "/api/v1/market"
            assert (await client.get(f"{base}/corpora")).status_code == 200
            facets = (await client.get(f"{base}/corpora/{corpus_id}/facets")).json()
            assert len(facets["countries"]) == 2
            scoped_facets = (
                await client.get(
                    f"{base}/corpora/{corpus_id}/facets?role=software_engineering"
                )
            ).json()
            assert scoped_facets["filters"] == {"role": "software_engineering"}
            assert sum(row["postings"] for row in scoped_facets["countries"]) == 4
            assert (
                await client.get(f"{base}/corpora/{corpus_id}/facets?role=invalid")
            ).status_code == 422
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
        app.dependency_overrides.pop(require_user, None)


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


async def test_name_only_bulk_preview_commits_audited_decision(
    market_factory, monkeypatch
):
    candidate = {"candidate_id": "onet31:synthetic-bulk", "example": "Prometheus",
                 "unique_postings": 120}
    alias = {"candidate_id": "onet31:synthetic-alias", "example": "Jenkins CI",
             "unique_postings": 110}
    suggestions = {candidate["candidate_id"]: {
        "version": "onet-candidate-triage/v3-name-only",
        "decision": "approve_new", "label": "technical_skill", "confidence": "high",
        "reason": "Monitoring platform", "plan_id": "synthetic-plan",
    }, alias["candidate_id"]: {
        "version": "onet-candidate-triage/v3-name-only",
        "decision": "approve_new", "label": "technical_skill", "confidence": "high",
        "reason": "CI tool", "plan_id": "synthetic-plan",
    }}
    monkeypatch.setattr(vocabulary, "_discovery", lambda: (
        "synthetic-run", {}, [candidate, alias]
    ))
    monkeypatch.setattr(vocabulary, "_suggestions", lambda *_: suggestions)

    async def override():
        async with market_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[require_admin] = lambda: "synthetic-admin"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            preview_response = await client.get("/api/v1/vocabulary/bulk-preview")
            assert preview_response.status_code == 200
            preview = preview_response.json()
            assert preview["total"] == 2
            assert preview["merge_alias"] == 1
            saved = await client.post("/api/v1/vocabulary/bulk-decisions", json={
                "preview_id": preview["preview_id"], "min_postings": 100,
                "limit": 200, "confirm": True,
            })
            assert saved.status_code == 200
            assert saved.json()["saved"] == 2
            repeated = await client.post("/api/v1/vocabulary/bulk-decisions", json={
                "preview_id": preview["preview_id"], "min_postings": 100,
                "limit": 200, "confirm": True,
            })
            assert repeated.status_code == 409
        async with market_factory() as session:
            decisions = list(await session.scalars(select(MarketCandidateDecision)))
            assert len(decisions) == 2
            assert all(row.reviewer_user_id == "synthetic-admin" for row in decisions)
            assert all("without job-context verification" in row.note for row in decisions)
            merged = next(row for row in decisions if row.decision == "merge_alias")
            assert merged.target_skill_id == "skill:jenkins"
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(require_admin, None)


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


async def test_learning_tasks_deduplicate_postings_and_respect_scope(
    market_factory, tmp_path, monkeypatch,
):
    from skillgap.market import learning_task_store

    monkeypatch.setattr(learning_task_store, "MIN_MATCHING_POSTINGS", 1)
    monkeypatch.setattr(learning_task_store, "MIN_SUPPORT", 1)
    path, corpus_id = synthetic_corpus(tmp_path, descriptions=(
        "Build REST APIs using Python. Build REST APIs using Python again.",
        "Build REST APIs using Python or Go.",
        "Build REST APIs using Python.",
        "Use Python for data analysis.",
    ))
    async with market_factory() as session:
        await import_corpus(session, path)
        batch = await batch_extract(session, corpus_id, "dictionary")
        pending = await learning_task_store.learning_task_report(
            session, batch["batch_id"], "skill:python", role=None,
        )
        assert pending["state"] == "preparing"
        built = await learning_task_store.build_learning_task_index(
            session, batch["batch_id"], "skill:python",
        )
        assert built == {"state": "ready", "matching_postings": 4}
        body = await learning_task_store.learning_task_report(
            session, batch["batch_id"], "skill:python", role="software_engineering",
            period="2025-01", country="United States",
        )
        assert body["state"] == "available"
        assert body["matching_postings"] == 2
        (item,) = body["items"]
        assert (item["id"], item["postings"]) == ("python-apis", 1)
        (example,) = item["examples"]
        offset = example["start_char"] - example["excerpt_start_char"]
        assert example["excerpt"][offset:offset + len("Python")] == "Python"


async def test_learning_tasks_use_every_matching_posting(market_factory, tmp_path):
    from skillgap.market.learning_task_bundle import export_learning_tasks, import_learning_tasks
    from skillgap.market.learning_task_store import (
        build_learning_task_snapshot,
        learning_task_report,
    )

    path, corpus_id = synthetic_corpus(
        tmp_path, descriptions=("Build REST APIs using Python.",) * 1_003,
    )
    async with market_factory() as session:
        await import_corpus(session, path)
        batch = await batch_extract(session, corpus_id, "dictionary")
        prepared = await build_learning_task_snapshot(session, batch["batch_id"])
        assert prepared["state"] == "ready"
        assert prepared["postings_with_mentions"] == 1_003
        assert await build_learning_task_snapshot(session, batch["batch_id"]) == prepared
        artifact = tmp_path / "learning-tasks.json.gz"
        exported = await export_learning_tasks(session, batch["batch_id"], artifact)
        # A separate database restore may allocate different numeric evidence IDs.
        with gzip.open(artifact, "rt", encoding="utf-8") as stream:
            bundle = json.load(stream)
        for reference in bundle["references"]:
            reference["source_id"] += 100_000
        for entry in bundle["entries"].values():
            for pointers in entry["matches"].values():
                for pointer in pointers:
                    pointer[1] += 100_000
        with gzip.open(artifact, "wt", encoding="utf-8") as stream:
            json.dump(bundle, stream)
        imported = await import_learning_tasks(session, batch["batch_id"], artifact)
        assert exported["source_pointers"] == imported["source_pointers"] == 1_003
        report = await learning_task_report(
            session, batch["batch_id"], "skill:python", role="software_engineering",
        )
        trend = await trend_report(session, batch["batch_id"], role="software_engineering")
        python = next(skill for skill in trend["skills"] if skill["skill_id"] == "skill:python")
        assert report["matching_postings"] == python["unique_postings"] == 1_003
        (item,) = report["items"]
        assert item["postings"] == 1_003
        assert len(item["examples"]) == 3


async def test_cybersecurity_retirement_publishes_a_new_version(
    market_factory, tmp_path, monkeypatch,
):
    from skillgap.market import learning_task_store, llm_merge
    from skillgap.market.learning_task_bundle import project_learning_tasks
    from skillgap.market.learning_task_store import (
        build_learning_task_snapshot,
        learning_task_report,
    )

    monkeypatch.setattr(learning_task_store, "MIN_MATCHING_POSTINGS", 1)
    monkeypatch.setattr(learning_task_store, "MIN_SUPPORT", 1)
    source, corpus_id = synthetic_corpus(tmp_path, descriptions=(
        "Work in Cybersecurity and triage alerts in SIEM.",
        "Cybersecurity experience requested.",
        "Maintain detection rules in SIEM. Build REST APIs using Python.",
        "Build REST APIs using Python.",
    ))
    async with market_factory() as session:
        await import_corpus(session, source)
        parent = await batch_extract(session, corpus_id, "dictionary")
        assert await ensure_skill_sets(session, parent["batch_id"]) == 4
        await build_learning_task_snapshot(session, parent["batch_id"])
        schema = session.bind.get_execution_options()["schema_translate_map"][None]

    # The publication CLI uses psycopg directly. Point it at the same disposable schema.
    connect = llm_merge.psycopg.connect
    monkeypatch.setattr(
        llm_merge.psycopg, "connect",
        lambda _url, **kwargs: connect(
            os.environ["TEST_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://"),
            options=f"-c search_path={schema}", **kwargs,
        ),
    )
    manifest = tmp_path / "published.json"
    manifest.write_text(json.dumps({"batch_id": parent["batch_id"]}))
    candidate = llm_merge.curate_reports(
        tmp_path, parent["batch_id"], retire_cybersecurity=True, publish=False,
    )
    assert json.loads(manifest.read_text())["batch_id"] == parent["batch_id"]
    with pytest.raises(ValueError, match="does not match the release pin"):
        llm_merge.curate_reports(
            tmp_path, parent["batch_id"], retire_cybersecurity=True, expected_batch_id="0" * 64,
        )
    llm_merge.curate_reports(
        tmp_path, parent["batch_id"], retire_cybersecurity=True, expected_batch_id=candidate,
    )
    child = json.loads(manifest.read_text())["batch_id"]
    assert child != parent["batch_id"]
    assert child == llm_merge.curate_reports(
        tmp_path, parent["batch_id"], retire_cybersecurity=True, expected_batch_id=candidate,
    )
    async with market_factory() as session:
        old = await trend_report(session, parent["batch_id"])
        new = await trend_report(session, child)
        assert new["batch_status"] == old["batch_status"] == "completed"
        assert new["total_postings"] == old["total_postings"] == 4
        assert new["extraction_config"]["reporting_retired_domain_ids"] == ["skill:cybersecurity"]
        old_names = {row["name"] for row in old["skills"]}
        new_names = {row["name"] for row in new["skills"]}
        assert old_names - new_names == {"Cybersecurity"}
        assert "SIEM" in new_names
        await session.commit()
        assert await ensure_skill_sets(session, child) == 4
        sets = MarketPostingSkillSet
        before = dict((await session.execute(select(sets.posting_key, sets.skill_ids)
                     .where(sets.batch_id == parent["batch_id"]))).tuples().all())
        after = dict((await session.execute(select(sets.posting_key, sets.skill_ids)
                    .where(sets.batch_id == child))).tuples().all())
        assert after == {
            key: [skill for skill in skills if skill != "skill:cybersecurity"]
            for key, skills in before.items()
        }
        prepared = await project_learning_tasks(session, parent["batch_id"], child)
        assert prepared["state"] == "ready"
        assert prepared["postings_with_mentions"] == 3
        old_tasks = await learning_task_report(
            session, parent["batch_id"], "skill:python", role="software_engineering",
        )
        new_tasks = await learning_task_report(
            session, child, "skill:python", role="software_engineering",
        )
        assert old_tasks["items"] and new_tasks["items"] == old_tasks["items"]
        rerun = await project_learning_tasks(session, parent["batch_id"], child)
        assert rerun["state"] == "ready"
