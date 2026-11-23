"""Transfer only prepared task counts and source pointers between copies of a batch."""

import gzip
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Integer, String, and_, any_, bindparam, column, func, select
from sqlalchemy.dialects.postgresql import ARRAY, JSON, insert
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import (
    MarketBatch,
    MarketPathwayModel,
    MarketSkillEvidence,
    MarketTrendCache,
    Skill,
)
from skillgap.market.learning_task_store import (
    INDEX_FORMAT,
    _index_key,
    _pathway_counts_key,
    _publish_index_key,
)
from skillgap.market.learning_tasks import VERSION
from skillgap.market.pathway_model import MODEL_VERSION

BUNDLE_FORMAT = "learning-task-bundle/v1"


async def _catalogue(session: AsyncSession, batch_id: str) -> tuple[MarketBatch, set[str]]:
    batch = await session.get(MarketBatch, batch_id)
    if batch is None or batch.status != "completed":
        raise ValueError("Choose a completed extraction batch")
    skills = await session.scalars(
        select(Skill.skill_id).where(Skill.taxonomy_version == batch.config["taxonomy_version"])
    )
    return batch, set(skills)


async def export_learning_tasks(
    session: AsyncSession,
    batch_id: str,
    path: Path,
) -> dict[str, Any]:
    batch, skills = await _catalogue(session, batch_id)
    marker = await session.get(MarketTrendCache, _publish_index_key(batch_id))
    if marker is None or marker.report.get("state") != "ready":
        raise ValueError("Build the full learning snapshot before exporting")
    skill_by_key = {_index_key(batch_id, skill): skill for skill in skills}
    cached = (
        await session.scalars(
            select(MarketTrendCache).where(
                MarketTrendCache.batch_id == batch_id,
                MarketTrendCache.cache_key == any_(bindparam("keys", type_=ARRAY(String(64)))),
            ),
            {"keys": sorted(skill_by_key)},
        )
    ).all()
    if len(cached) != len(skills):
        raise ValueError("Some skills are missing from the snapshot")
    entries = {skill_by_key[row.cache_key]: row.report for row in cached}
    pointers = sorted(
        {
            pointer
            for report in entries.values()
            for pairs in report["matches"].values()
            for _, pointer in pairs
        }
    )
    evidence = MarketSkillEvidence
    references = (
        (
            await session.execute(
                select(
                    evidence.evidence_id.label("source_id"),
                    evidence.skill_id,
                    evidence.posting_key,
                    evidence.start_char,
                    evidence.end_char,
                ).where(
                    evidence.batch_id == batch_id,
                    evidence.evidence_id == any_(bindparam("pointers", type_=ARRAY(Integer))),
                ),
                {"pointers": pointers},
            )
        )
        .mappings()
        .all()
    )
    if len(references) != len(pointers):
        raise ValueError("Some task source pointers are missing")
    pathways = await session.get(MarketTrendCache, _pathway_counts_key(batch_id))
    model = await session.get(MarketPathwayModel, (batch_id, MODEL_VERSION))
    bundle = {
        "format": BUNDLE_FORMAT,
        "batch_id": batch_id,
        "corpus_id": batch.corpus_id,
        "taxonomy": batch.config["taxonomy_version"],
        "rules": VERSION,
        "summary": marker.report,
        "pathways": pathways.report if pathways is not None else None,
        "entries": entries,
        "references": [dict(reference) for reference in references],
    }
    if model is not None:
        bundle["pathway_model"] = {
            "model_version": model.model_version, "trained_at": model.trained_at.isoformat(),
            "families": model.families, "features": model.features,
            "coefficients": model.coefficients, "intercepts": model.intercepts,
            "train_postings": model.train_postings, "test_postings": model.test_postings,
            "metrics": model.metrics, "params": model.params,
        }
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        json.dump(bundle, stream, ensure_ascii=False, separators=(",", ":"))
    return {**marker.report, "source_pointers": len(pointers), "bundle": str(path)}


async def import_learning_tasks(
    session: AsyncSession,
    batch_id: str,
    path: Path,
) -> dict[str, Any]:
    batch, skills = await _catalogue(session, batch_id)
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        bundle = json.load(stream)
    if (
        bundle.get("format") != BUNDLE_FORMAT
        or bundle.get("batch_id") != batch_id
        or bundle.get("corpus_id") != batch.corpus_id
        or bundle.get("taxonomy") != batch.config["taxonomy_version"]
        or bundle.get("rules") != VERSION
    ):
        raise ValueError("This bundle belongs to a different batch, vocabulary or rules version")
    entries = bundle["entries"]
    summary = bundle["summary"]
    if (
        summary.get("state") != "ready"
        or summary.get("format") != INDEX_FORMAT
        or summary.get("batch_id") != batch_id
        or summary.get("rules") != VERSION
    ):
        raise ValueError("The readiness marker does not match the requested snapshot")
    if not skills or set(entries) != skills or bundle["summary"]["indexed_skills"] != len(skills):
        raise ValueError("The bundle does not cover the entire skill catalogue")
    if any(report.get("format") != INDEX_FORMAT for report in entries.values()):
        raise ValueError("Invalid task index format in bundle")
    model = bundle.get("pathway_model")
    if model is not None and (
        model.get("model_version") != MODEL_VERSION or not set(model["features"]) <= skills
    ):
        raise ValueError("The pathway model does not match this reporting vocabulary")

    # Resolve by immutable source identity because independent imports can assign different IDs.
    refs = (
        func.json_to_recordset(bindparam("refs", type_=JSON))
        .table_valued(
            column("source_id", Integer),
            column("posting_key", String),
            column("skill_id", String),
            column("start_char", Integer),
            column("end_char", Integer),
        )
        .render_derived(with_types=True)
    )
    evidence = MarketSkillEvidence
    match = select(refs.c.source_id, evidence.evidence_id).join(
        evidence,
        and_(
            evidence.batch_id == batch_id,
            evidence.posting_key == refs.c.posting_key,
            evidence.skill_id == refs.c.skill_id,
            evidence.start_char == refs.c.start_char,
            evidence.end_char == refs.c.end_char,
        ),
    )
    local_ids: dict[int, int] = {}
    references = bundle["references"]
    for start in range(0, len(references), 3000):
        chunk = references[start : start + 3000]
        rows = await session.execute(match, {"refs": chunk})
        local_ids.update(rows.tuples().all())
    if len(local_ids) != len(references):
        raise ValueError("Some evidence references do not exist in this database")

    indexed = []
    for skill, report in entries.items():
        report["matches"] = {
            task_id: [[key, local_ids[pointer]] for key, pointer in pairs]
            for task_id, pairs in report["matches"].items()
        }
        indexed.append(
            {
                "cache_key": _index_key(batch_id, skill),
                "batch_id": batch_id,
                "report": report,
            }
        )
    if bundle.get("pathways") is not None:
        indexed.append(
            {
                "cache_key": _pathway_counts_key(batch_id),
                "batch_id": batch_id,
                "report": bundle["pathways"],
            }
        )
    indexed.append(
        {
            "cache_key": _publish_index_key(batch_id),
            "batch_id": batch_id,
            "report": bundle["summary"],
        }
    )
    for start in range(0, len(indexed), 500):
        stmt = insert(MarketTrendCache).values(indexed[start : start + 500])
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[MarketTrendCache.cache_key],
                set_={"report": stmt.excluded.report},
            )
        )
    if model is not None:
        model = {**model, "trained_at": datetime.fromisoformat(model["trained_at"])}
        model_insert = insert(MarketPathwayModel).values(batch_id=batch_id, **model)
        await session.execute(model_insert.on_conflict_do_update(
            index_elements=[MarketPathwayModel.batch_id, MarketPathwayModel.model_version],
            set_={name: getattr(model_insert.excluded, name) for name in model
                  if name != "model_version"},
        ))
    await session.commit()
    return {**bundle["summary"], "source_pointers": len(local_ids)}
