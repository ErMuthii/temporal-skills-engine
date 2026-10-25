"""Write a Wikidata link set into PostgreSQL and read its broader-skill map (ADR 0003)."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import Skill, SkillEntity, SkillRelation, SkillRelationBuild


def read_link_set(link_dir: Path) -> dict[str, Any]:
    manifest = json.loads((link_dir / "manifest.json").read_text(encoding="utf-8"))
    links = json.loads((link_dir / "links.json").read_text(encoding="utf-8"))
    relations = json.loads((link_dir / "relations.json").read_text(encoding="utf-8"))
    return {"manifest": manifest, "links": links, "relations": relations}


async def load_relations(session: AsyncSession, link_dir: Path) -> dict[str, Any]:
    """Store one link set once; a version already stored is left unchanged."""
    data = read_link_set(link_dir)
    manifest = data["manifest"]
    version = manifest["relation_version"]
    if await session.get(SkillRelationBuild, version) is not None:
        return {"relation_version": version, "loaded": False}
    taxonomy_version = manifest["taxonomy_version"]
    known = set(
        (await session.scalars(
            select(Skill.skill_id).where(Skill.taxonomy_version == taxonomy_version)
        )).all()
    )
    if not known:
        raise ValueError(
            f"Taxonomy {taxonomy_version} has no stored skills; extract or register it first"
        )
    missing = {key for key in data["links"] if key not in known}
    if missing:
        raise ValueError(f"Link set names skills outside {taxonomy_version}: {sorted(missing)[:5]}")
    session.add(SkillRelationBuild(
        relation_version=version,
        taxonomy_version=taxonomy_version,
        snapshot_id=manifest["snapshot_id"],
        retrieved_at=datetime.fromisoformat(manifest["retrieved_at"]),
        classes_sha256=manifest["classes_sha256"],
        overrides_sha256=manifest["overrides_sha256"],
        linker_version=manifest["linker_version"],
        counts=manifest["counts"],
        built_at=datetime.now(UTC),
    ))
    await session.flush()
    for key, link in sorted(data["links"].items()):
        session.add(SkillEntity(
            relation_version=version,
            skill_id=key,
            taxonomy_version=taxonomy_version,
            qid=link["qid"],
            wikidata_label=link["wikidata_label"],
            description=link["description"],
            status=link["status"],
            basis=link["basis"],
            kind_hint=link["kind_hint"],
            type_qids=link["type_qids"],
            candidates=link["candidates"],
        ))
    for row in data["relations"]:
        session.add(SkillRelation(
            relation_version=version,
            source_skill_id=row["source"],
            relation=row["relation"],
            target_skill_id=row["target"],
            taxonomy_version=taxonomy_version,
            hops=row["hops"],
            basis=row["basis"],
            via=row["via"],
        ))
    await session.commit()
    return {"relation_version": version, "loaded": True, **manifest["counts"]}


async def latest_build(session: AsyncSession, taxonomy_version: str) -> SkillRelationBuild | None:
    build: SkillRelationBuild | None = await session.scalar(
        select(SkillRelationBuild)
        .where(SkillRelationBuild.taxonomy_version == taxonomy_version)
        .order_by(SkillRelationBuild.built_at.desc())
        .limit(1)
    )
    return build


async def broader_map(
    session: AsyncSession, taxonomy_version: str
) -> tuple[dict[str, Any] | None, dict[str, list[str]]]:
    """Each broad skill with the narrower skills that point to it, from the newest link set."""
    build = await latest_build(session, taxonomy_version)
    if build is None:
        return None, {}
    rows = await session.execute(
        select(SkillRelation.target_skill_id, SkillRelation.source_skill_id)
        .where(SkillRelation.relation_version == build.relation_version)
        .order_by(SkillRelation.target_skill_id, SkillRelation.source_skill_id)
    )
    narrower: dict[str, list[str]] = {}
    for target, source in rows:
        narrower.setdefault(target, []).append(source)
    provenance = {
        "relation_version": build.relation_version,
        "source": "Wikidata (CC0)",
        "snapshot_id": build.snapshot_id,
        "retrieved_at": build.retrieved_at.isoformat(),
    }
    return provenance, narrower


async def skill_graph(session: AsyncSession, taxonomy_version: str) -> dict[str, Any]:
    """Nodes and edges for inspection: every skill, its link, and the derived edges."""
    build = await latest_build(session, taxonomy_version)
    if build is None:
        raise ValueError("No Wikidata link set is stored for this taxonomy version")
    names = dict((await session.execute(
        select(Skill.skill_id, Skill.name).where(Skill.taxonomy_version == taxonomy_version)
    )).tuples().all())
    entities = (await session.scalars(
        select(SkillEntity).where(SkillEntity.relation_version == build.relation_version)
        .order_by(SkillEntity.skill_id)
    )).all()
    edges = (await session.scalars(
        select(SkillRelation).where(SkillRelation.relation_version == build.relation_version)
        .order_by(SkillRelation.source_skill_id, SkillRelation.target_skill_id)
    )).all()
    return {
        "relation_version": build.relation_version,
        "taxonomy_version": taxonomy_version,
        "snapshot": {"snapshot_id": build.snapshot_id,
                     "retrieved_at": build.retrieved_at.isoformat(), "source": "Wikidata (CC0)"},
        "counts": build.counts,
        "nodes": [
            {"skill_id": row.skill_id, "name": names.get(row.skill_id, row.skill_id),
             "qid": row.qid, "status": row.status, "wikidata_label": row.wikidata_label,
             "kind_hint": row.kind_hint}
            for row in entities
        ],
        "edges": [
            {"source": row.source_skill_id, "target": row.target_skill_id,
             "relation": row.relation, "hops": row.hops, "basis": row.basis, "via": row.via}
            for row in edges
        ],
    }
