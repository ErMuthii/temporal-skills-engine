"""Build full-corpus task evidence once per skill and read filtered task counts."""

import json
import logging
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date
from typing import Any, cast

from sqlalchemy import String, and_, any_, bindparam, func, select
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.core.config import settings
from skillgap.database.models import (
    MarketBatch,
    MarketPosting,
    MarketPostingRole,
    MarketSkillEvidence,
    MarketTrendCache,
    Skill,
)
from skillgap.database.session import SessionFactory
from skillgap.market.corpus import digest_json
from skillgap.market.learning_activities import ACTIVITIES, DOMAIN_NAMES, Activity, normalized_name
from skillgap.market.learning_tasks import TASKS, VERSION, Task, tasks_at_mention
from skillgap.market.report_transport import ReportBytesCache
from skillgap.market.role_store import active_role_version
from skillgap.market.roles import ROLE_BY_ID
from skillgap.market.usage_clusters import sentence_bounds

INDEX_FORMAT = "learning-task-index/v1"
MIN_SUPPORT = 5
MIN_MATCHING_POSTINGS = 30
EXAMPLE_LIMIT = 3
completed_tasks = ReportBytesCache(max_bytes=4 * 1024 * 1024, max_entries=128)

logger = logging.getLogger(__name__)
_pending: set[tuple[str, str]] = set()


def reserve_learning_task_build(batch_id: str, skill_id: str) -> bool:
    key = (batch_id, skill_id)
    if key in _pending or len(_pending) >= 2:
        return False
    _pending.add(key)
    return True


async def prepare_learning_task_index(batch_id: str, skill_id: str) -> None:
    try:
        async with SessionFactory() as session:
            await build_learning_task_index(session, batch_id, skill_id)
    except Exception:
        logger.exception("Could not build learning task evidence for %s in %s", skill_id, batch_id)
    finally:
        _pending.discard((batch_id, skill_id))


def _index_key(batch_id: str, skill_id: str) -> str:
    return digest_json([INDEX_FORMAT, VERSION, batch_id, skill_id])


def _publish_index_key(batch_id: str) -> str:
    return digest_json([INDEX_FORMAT, VERSION, batch_id, "all-skills-ready"])


def _pathway_counts_key(batch_id: str) -> str:
    return digest_json([INDEX_FORMAT, VERSION, batch_id, "pathway-counts"])


async def prepare_learning_task_pathways(session: AsyncSession, batch_id: str) -> dict[str, Any]:
    """Warm the standard pathway denominators with one database aggregation."""
    batch = await session.get(MarketBatch, batch_id)
    if batch is None or not await learning_snapshot_ready(session, batch_id):
        raise ValueError("Build the full learning snapshot before preparing pathway counts")
    key = _pathway_counts_key(batch_id)
    existing = await session.get(MarketTrendCache, key)
    if existing is not None:
        return {"state": "ready", "pathway_counts": len(existing.report["counts"])}
    evidence = MarketSkillEvidence
    posting = MarketPosting
    rows = await session.execute(
        select(
            evidence.skill_id, posting.role_family, func.count(func.distinct(evidence.posting_key))
        )
        .join(
            posting,
            and_(posting.corpus_id == batch.corpus_id, posting.posting_key == evidence.posting_key),
        )
        .where(evidence.batch_id == batch_id, evidence.skill_id.is_not(None))
        .group_by(evidence.skill_id, posting.role_family)
    )
    counts: dict[str, dict[str, int]] = defaultdict(dict)
    for skill_id, role, count in rows:
        counts[skill_id][role] = count
    await session.execute(
        insert(MarketTrendCache)
        .values(
            cache_key=key,
            batch_id=batch_id,
            report={"counts": counts},
        )
        .on_conflict_do_nothing(index_elements=[MarketTrendCache.cache_key])
    )
    await session.commit()
    return {"state": "ready", "pathway_counts": len(counts)}


async def learning_snapshot_ready(session: AsyncSession, batch_id: str) -> bool:
    row = await session.get(MarketTrendCache, _publish_index_key(batch_id))
    return row is not None and row.report.get("state") == "ready"


async def build_learning_task_snapshot(
    session: AsyncSession,
    batch_id: str,
    progress: Callable[[int], None] | None = None,
) -> dict[str, Any]:
    """Prepare every skill from one pass over the batch and commit the release atomically."""
    batch = await session.get(MarketBatch, batch_id)
    if batch is None or batch.status != "completed":
        raise ValueError("Choose a completed extraction batch")
    key = _publish_index_key(batch_id)
    lock_id = int.from_bytes(bytes.fromhex(key[:16]), signed=True)
    if not await session.scalar(select(func.pg_try_advisory_xact_lock(lock_id))):
        return {"state": "preparing"}
    saved = await session.get(MarketTrendCache, key)
    if saved is not None:
        return saved.report

    vocabulary = (
        await session.scalars(
            select(Skill).where(
                Skill.taxonomy_version == batch.config.get("taxonomy_version"),
            )
        )
    ).all()
    if not vocabulary:
        raise ValueError("The selected batch has no stored skill catalogue")
    eligible = {
        skill.skill_id
        for skill in vocabulary
        if normalized_name(skill.name) not in DOMAIN_NAMES and skill.kind != "certification"
    }
    totals: Counter[str] = Counter()
    matched: dict[str, dict[str, list[list[Any]]]] = defaultdict(lambda: defaultdict(list))

    evidence = MarketSkillEvidence
    posting = MarketPosting
    # Aggregate spans before fetching the text, so each description is transferred once.
    mentions = (
        select(
            evidence.posting_key,
            func.json_agg(
                func.json_build_array(
                    evidence.skill_id,
                    evidence.evidence_id,
                    evidence.start_char,
                    evidence.end_char,
                    evidence.surface,
                )
            ).label("spans"),
        )
        .where(evidence.batch_id == batch_id, evidence.skill_id.is_not(None))
        .group_by(evidence.posting_key)
        .cte()
    )
    await session.execute(sql_text("SET LOCAL cursor_tuple_fraction = 1"))
    query = (
        select(posting.posting_key, posting.description_text, mentions.c.spans)
        .join(mentions, mentions.c.posting_key == posting.posting_key)
        .where(posting.corpus_id == batch.corpus_id)
        .execution_options(yield_per=512)
    )
    processed = 0
    rows = await session.stream(query)
    try:
        async for posting_key, description, spans in rows:
            processed += 1
            totals.update({span[0] for span in spans})
            seen: set[tuple[str, str]] = set()
            for skill_id, evidence_id, start, end, surface in sorted(
                spans, key=lambda span: span[2]
            ):
                if skill_id not in eligible or description[start:end] != surface:
                    continue
                left, right = sentence_bounds(description, start, end)
                for task in tasks_at_mention(
                    skill_id,
                    description[left:right],
                    start - left,
                    end - left,
                ):
                    if (skill_id, task.id) not in seen:
                        matched[skill_id][task.id].append([posting_key, evidence_id])
                        seen.add((skill_id, task.id))
            if progress and processed % 10_000 == 0:
                progress(processed)
    finally:
        await rows.close()

    indexes = [
        {
            "cache_key": _index_key(batch_id, skill.skill_id),
            "batch_id": batch_id,
            "report": {
                "format": INDEX_FORMAT,
                "matching_postings": totals[skill.skill_id],
                "matches": matched.get(skill.skill_id, {}),
            },
        }
        for skill in vocabulary
    ]
    for offset in range(0, len(indexes), 500):
        statement = insert(MarketTrendCache).values(indexes[offset : offset + 500])
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[MarketTrendCache.cache_key],
                set_={"report": statement.excluded.report},
            )
        )
    summary = {
        "state": "ready",
        "format": INDEX_FORMAT,
        "rules": VERSION,
        "batch_id": batch_id,
        "indexed_skills": len(indexes),
        "postings_with_mentions": processed,
        "skills_with_task_matches": len(matched),
    }
    await session.execute(
        insert(MarketTrendCache).values(
            cache_key=key,
            batch_id=batch_id,
            report=summary,
        )
    )
    await session.commit()
    return summary


async def build_learning_task_index(
    session: AsyncSession,
    batch_id: str,
    skill_id: str,
) -> dict[str, Any]:
    """Scan every recorded mention. Store one source pointer per posting and task."""
    batch = await session.get(MarketBatch, batch_id)
    if batch is None or batch.status != "completed":
        raise ValueError("Choose a completed extraction batch")
    key = _index_key(batch_id, skill_id)
    lock_id = int.from_bytes(bytes.fromhex(key[:16]), signed=True)
    if not await session.scalar(select(func.pg_try_advisory_xact_lock(lock_id))):
        return {"state": "preparing"}
    saved = await session.get(MarketTrendCache, key)
    if saved is not None:
        return {"state": "ready", "matching_postings": saved.report["matching_postings"]}

    evidence = MarketSkillEvidence
    posting = MarketPosting
    # Return the description once per posting, even when it contains several mentions.
    mentions = (
        select(
            evidence.posting_key,
            func.json_agg(
                func.json_build_array(
                    evidence.evidence_id,
                    evidence.start_char,
                    evidence.end_char,
                    evidence.surface,
                )
            ).label("spans"),
        )
        .where(evidence.batch_id == batch_id, evidence.skill_id == skill_id)
        .group_by(evidence.posting_key)
        .cte()
    )
    query = (
        select(posting.posting_key, posting.description_text, mentions.c.spans)
        .join(mentions, mentions.c.posting_key == posting.posting_key)
        .where(posting.corpus_id == batch.corpus_id)
        .execution_options(yield_per=512)
    )
    matched: dict[str, list[list[Any]]] = defaultdict(list)
    matching_postings = 0
    rows = await session.stream(query)
    try:
        async for posting_key, text, spans in rows:
            matching_postings += 1
            seen = set()
            for evidence_id, start, end, surface in sorted(spans, key=lambda span: span[1]):
                if text[start:end] != surface:
                    continue
                left, right = sentence_bounds(text, start, end)
                for task in tasks_at_mention(skill_id, text[left:right], start - left, end - left):
                    if task.id not in seen:
                        matched[task.id].append([posting_key, evidence_id])
                        seen.add(task.id)
    finally:
        await rows.close()
    await session.execute(
        insert(MarketTrendCache)
        .values(
            cache_key=key,
            batch_id=batch_id,
            report={
                "format": INDEX_FORMAT,
                "matching_postings": matching_postings,
                "matches": matched,
            },
        )
        .on_conflict_do_nothing(index_elements=[MarketTrendCache.cache_key])
    )
    await session.commit()
    return {"state": "ready", "matching_postings": matching_postings}


async def learning_task_report(
    session: AsyncSession,
    batch_id: str,
    skill_id: str,
    *,
    role: str | None,
    country: str | None = None,
    period: str | None = None,
    target_role: str | None = None,
) -> dict[str, Any]:
    batch = await session.get(MarketBatch, batch_id)
    if batch is None:
        raise ValueError("Extraction batch not found")
    specific = ROLE_BY_ID.get(target_role) if target_role else None
    if target_role and (specific is None or specific.family != role):
        raise ValueError("That role is not part of the chosen pathway")
    body: dict[str, Any] = {
        "version": VERSION,
        "batch_id": batch_id,
        "skill_id": skill_id,
        "filters": {"role": role, "country": country, "period": period, "target_role": target_role},
        "matching_postings": 0,
        "items": [],
    }
    if batch.status != "completed":
        return {**body, "state": "unavailable"}
    skill = await session.get(Skill, (batch.config.get("taxonomy_version"), skill_id))
    if skill is None:
        return {**body, "state": "unavailable"}
    body.update(skill_name=skill.name, skill_kind=skill.kind)
    if normalized_name(skill.name) in DOMAIN_NAMES or skill.kind == "certification":
        return {**body, "state": "not_applicable"}
    version = await active_role_version(session, batch.corpus_id) if specific else None
    if specific and version is None:
        return {**body, "state": "unavailable"}
    cache_key = json.dumps(
        [INDEX_FORMAT, VERSION, batch_id, skill_id, role, country, period, target_role, version],
    )
    cached = completed_tasks.get(cache_key)
    if cached is not None:
        return cast(dict[str, Any], json.loads(cached))
    index = await session.get(MarketTrendCache, _index_key(batch_id, skill_id))
    if index is None:
        state = "unavailable" if batch_id == settings.market_presentation_batch_id else "preparing"
        return {**body, "state": state}

    posting = MarketPosting
    evidence = MarketSkillEvidence
    scope = select(posting.posting_key, posting.posted_at).where(
        posting.corpus_id == batch.corpus_id
    )
    if role:
        scope = scope.where(posting.role_family == role)
    if country:
        scope = scope.where(
            posting.country.is_(None) if country == "Unknown" else posting.country == country
        )
    if period:
        scope = scope.where(posting.period == date.fromisoformat(f"{period}-01"))
    if specific:
        assigned = MarketPostingRole
        scope = scope.join(
            assigned,
            and_(
                assigned.corpus_id == posting.corpus_id,
                assigned.posting_key == posting.posting_key,
                assigned.role_version == version,
                assigned.role_id == specific.role_id,
            ),
        )
    filtered = bool(role or country or period or specific)
    warmed = (
        await session.get(MarketTrendCache, _pathway_counts_key(batch_id))
        if role and not (country or period or specific)
        else None
    )
    if warmed is not None:
        total = warmed.report["counts"].get(skill_id, {}).get(role, 0)
    elif filtered:
        selected = scope.subquery()
        total = await session.scalar(
            select(func.count(func.distinct(evidence.posting_key)))
            .join(selected, selected.c.posting_key == evidence.posting_key)
            .where(evidence.batch_id == batch_id, evidence.skill_id == skill_id)
        )
    else:
        total = index.report["matching_postings"]
    matches = index.report["matches"]
    task_options: tuple[Activity | Task, ...] = (*ACTIVITIES, *TASKS.get(skill_id, ()))
    task_by_id = {task.id: task for task in task_options}
    items = []
    if total >= MIN_MATCHING_POSTINGS:
        posting_keys = {key for pointers in matches.values() for key, _ in pointers}
        if posting_keys:
            dates = dict(
                (
                    await session.execute(
                        scope.where(
                            posting.posting_key
                            == any_(
                                bindparam(
                                    "task_posting_keys",
                                    type_=ARRAY(String(64)),
                                )
                            )
                        ),
                        {"task_posting_keys": sorted(posting_keys)},
                    )
                )
                .tuples()
                .all()
            )
            for task_id, pointers in matches.items():
                scoped = [(key, pointer) for key, pointer in pointers if key in dates]
                if len(scoped) >= MIN_SUPPORT:
                    task = task_by_id[task_id]
                    recent = sorted(scoped, key=lambda item: (-dates[item[0]].timestamp(), item[0]))
                    items.append(
                        {
                            "id": task_id,
                            "postings": len(scoped),
                            "practice": task.practice,
                            "title": (
                                f"{task.title} with {skill.name}"
                                if isinstance(task, Activity)
                                else task.title
                            ),
                            "pointers": [pointer for _, pointer in recent[:EXAMPLE_LIMIT]],
                        }
                    )
    items = sorted(items, key=lambda item: (-item["postings"], item["id"]))[:5]
    pointers = [pointer for item in items for pointer in item["pointers"]]
    examples = {}
    if pointers:
        rows = await session.execute(
            select(posting, evidence)
            .join(
                evidence,
                and_(
                    evidence.batch_id == batch_id,
                    evidence.posting_key == posting.posting_key,
                ),
            )
            .where(posting.corpus_id == batch.corpus_id, evidence.evidence_id.in_(pointers))
        )
        for row, mention in rows:
            text, start, end = row.description_text, mention.start_char, mention.end_char
            if text[start:end] != mention.surface:
                continue
            left, right = sentence_bounds(text, start, end)
            examples[mention.evidence_id] = {
                "posting_key": row.posting_key,
                "title": row.title,
                "company": row.company,
                "source_url": row.source_url,
                "posted_at": row.posted_at.isoformat(),
                "country": row.country,
                "excerpt": text[left:right],
                "surface": mention.surface,
                "excerpt_start_char": left,
                "start_char": start,
                "end_char": end,
                "excerpt_has_more_before": left > 0,
                "excerpt_has_more_after": right < len(text),
            }
    for item in items:
        item["examples"] = [
            examples[pointer] for pointer in item.pop("pointers") if pointer in examples
        ]
    result = {
        **body,
        "state": "available" if items else "insufficient_evidence",
        "matching_postings": total,
        "items": items,
    }
    completed_tasks.put(cache_key, json.dumps(result, ensure_ascii=False).encode("utf-8"))
    return result
