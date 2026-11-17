"""Build and read usage clusters for a completed batch (see `usage_clusters`)."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import (
    MarketBatch,
    MarketPosting,
    MarketSkillEvidence,
    MarketSkillUsage,
    MarketSkillUsageBuild,
)
from skillgap.market.explanations import ROLE_LABELS
from skillgap.market.profiles import pooled_profile
from skillgap.market.statistics import trend_report
from skillgap.market.usage_clusters import (
    MIN_SENTENCES,
    MODEL_ID,
    PER_SKILL,
    SEED,
    USAGE_VERSION,
    Encoder,
    SentenceItem,
    alias_pattern,
    cluster_skill,
    mask,
    sample_items,
    sentence_bounds,
)
from skillgap.market.vocabulary_store import batch_vocabulary

ALL = "all"
TOP_N = 30
CANDIDATES = 1500
MIN_SKILL_POSTINGS = 30


async def _completed(session: AsyncSession, batch_id: str) -> MarketBatch:
    batch = await session.get(MarketBatch, batch_id)
    if batch is None:
        raise ValueError("Extraction batch not found")
    if batch.status != "completed":
        raise ValueError("Usage clusters need a completed extraction batch")
    return batch


async def _candidates(
    session: AsyncSession, batch: MarketBatch, skill_id: str, role: str | None,
    names: list[str],
) -> list[SentenceItem]:
    """First mention per posting for a deterministic, hash-ordered superset of postings."""
    evidence = MarketSkillEvidence
    first = (
        select(evidence.posting_key, evidence.start_char, evidence.end_char, evidence.surface)
        .where(evidence.batch_id == batch.batch_id, evidence.skill_id == skill_id)
        .distinct(evidence.posting_key)
        .order_by(evidence.posting_key, evidence.start_char)
    )
    if role is not None:
        first = first.join(MarketPosting, and_(
            MarketPosting.corpus_id == batch.corpus_id,
            MarketPosting.posting_key == evidence.posting_key,
        )).where(MarketPosting.role_family == role)
    rows = first.subquery()
    ordered = (
        select(rows)
        .order_by(func.md5(
            func.concat(literal(f"{USAGE_VERSION}:{skill_id}:"), rows.c.posting_key)
        ))
        .limit(CANDIDATES)
    )
    mentions = (await session.execute(ordered)).all()
    keys = [row.posting_key for row in mentions]
    if not keys:
        return []
    postings = {
        row.posting_key: row for row in (await session.execute(
            select(MarketPosting.posting_key, MarketPosting.company,
                   MarketPosting.description_text)
            .where(MarketPosting.corpus_id == batch.corpus_id,
                   MarketPosting.posting_key.in_(keys))
        )).all()
    }
    others: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    for row in (await session.execute(
        select(evidence.posting_key, evidence.skill_id, evidence.start_char, evidence.end_char)
        .where(evidence.batch_id == batch.batch_id, evidence.posting_key.in_(keys),
               evidence.skill_id.is_not(None))
    )).all():
        others[row.posting_key].append((row.skill_id, row.start_char, row.end_char))
    pattern = alias_pattern(names)
    items: list[SentenceItem] = []
    for mention in mentions:
        posting = postings.get(mention.posting_key)
        if posting is None:
            continue
        text = posting.description_text
        if text[mention.start_char:mention.end_char] != mention.surface:
            continue
        left, right = sentence_bounds(text, mention.start_char, mention.end_char)
        items.append(SentenceItem(
            posting_key=mention.posting_key,
            company=posting.company or "",
            sentence_start=left,
            sentence_end=right,
            mention_start=mention.start_char,
            mention_end=mention.end_char,
            surface=mention.surface,
            masked=mask(text[left:right], pattern),
            co_skill_ids=frozenset(
                other for other, start, end in others[mention.posting_key]
                if left <= start and end <= right
            ),
        ))
    return items


async def build_usage_clusters(
    session: AsyncSession, batch_id: str, encode: Encoder, model_revision: str,
    *, top_n: int = TOP_N, per_skill: int = PER_SKILL, minimum_sample: int = MIN_SKILL_POSTINGS,
) -> dict[str, Any]:
    """Cluster each pathway's top skills once per batch; rows and marker in one transaction."""
    existing = await session.get(MarketSkillUsageBuild, (batch_id, USAGE_VERSION))
    if existing is not None:
        return {"batch_id": batch_id, "usage_version": USAGE_VERSION, "built": False,
                "skill_rows": existing.skill_rows}
    batch = await _completed(session, batch_id)
    vocabulary = await batch_vocabulary(session, batch_id)
    terms = {term.id: term for term in vocabulary.terms}
    kinds: dict[str, str | None] = {term.id: term.kind for term in vocabulary.terms}
    cache: dict[str, Any] = {}

    def cached_encode(texts: list[str]) -> list[Any]:
        missing = [text for text in dict.fromkeys(texts) if text not in cache]
        if missing:
            for text, vector in zip(missing, encode(missing), strict=True):
                cache[text] = vector
        return [cache[text] for text in texts]

    rows: list[MarketSkillUsage] = []
    states: dict[str, int] = defaultdict(int)
    for role in [None, *ROLE_LABELS]:
        trend = await trend_report(session, batch_id, role=role, minimum_sample=minimum_sample)
        profile = pooled_profile(trend, minimum_sample=minimum_sample)
        if profile["state"] != "complete":
            continue
        top = [item for item in profile["skills"] if item["postings"] >= minimum_sample]
        for item in top[:top_n]:
            term = terms.get(item["skill_id"])
            if term is None:
                continue
            names = [term.name, *term.aliases]
            candidates = await _candidates(session, batch, term.id, role, names)
            sampled = sample_items(candidates, term.id, limit=per_skill)
            stop_terms = frozenset(word.casefold() for name in names for word in name.split())
            result = cluster_skill(sampled, cached_encode, stop_terms=stop_terms, kinds=kinds,
                                   skill_id=term.id)
            states[result["state"]] += 1
            rows.append(MarketSkillUsage(
                batch_id=batch_id, usage_version=USAGE_VERSION, role_family=role or ALL,
                skill_id=term.id, state=result["state"], mentions_available=item["postings"],
                sentences_used=result["sentences_used"], k=result["k"],
                silhouette=result["silhouette"], clusters=result["clusters"],
            ))
    session.add_all(rows)
    session.add(MarketSkillUsageBuild(
        batch_id=batch_id, usage_version=USAGE_VERSION, model_id=MODEL_ID,
        model_revision=model_revision,
        params={"top_n": top_n, "per_skill": per_skill, "seed": SEED,
                "min_sentences": MIN_SENTENCES, "candidates": CANDIDATES},
        skill_rows=len(rows), built_at=datetime.now(UTC),
    ))
    # One transaction with the marker, so a half-built set is never read as complete.
    await session.commit()
    return {"batch_id": batch_id, "usage_version": USAGE_VERSION, "built": True,
            "skill_rows": len(rows), "states": dict(states)}


async def skill_usage(
    session: AsyncSession, batch_id: str, skill_id: str, *, role: str | None
) -> dict[str, Any]:
    """The groups for one skill, with excerpts rebuilt from the posting text."""
    batch = await session.get(MarketBatch, batch_id)
    if batch is None:
        raise ValueError("Extraction batch not found")
    base: dict[str, Any] = {"batch_id": batch_id, "skill_id": skill_id, "role": role,
                            "usage_version": USAGE_VERSION}
    build = await session.get(MarketSkillUsageBuild, (batch_id, USAGE_VERSION))
    if build is None:
        return {**base, "state": "not_built"}
    row = await session.get(MarketSkillUsage, (batch_id, USAGE_VERSION, role or ALL, skill_id))
    if row is None:
        return {**base, "state": "not_in_top"}
    keys = sorted({example["posting_key"] for cluster in row.clusters
                   for example in cluster["examples"]})
    postings = {
        posting.posting_key: posting for posting in (await session.scalars(
            select(MarketPosting).where(MarketPosting.corpus_id == batch.corpus_id,
                                        MarketPosting.posting_key.in_(keys))
        )).all()
    } if keys else {}
    vocabulary = await batch_vocabulary(session, batch_id)
    names = {term.id: term.name for term in vocabulary.terms}
    clusters = []
    for cluster in row.clusters:
        examples = []
        for example in cluster["examples"]:
            posting = postings.get(example["posting_key"])
            if posting is None:
                continue
            text = posting.description_text
            if text[example["mention_start"]:example["mention_end"]] != example["surface"]:
                continue
            left, right = example["sentence_start"], example["sentence_end"]
            examples.append({
                "posting_key": posting.posting_key, "title": posting.title,
                "company": posting.company, "source_url": posting.source_url,
                "posted_at": posting.posted_at.isoformat(), "country": posting.country,
                "role_family": posting.role_family, "surface": example["surface"],
                "start_char": example["mention_start"], "end_char": example["mention_end"],
                "excerpt": text[left:right], "excerpt_start_char": left,
                "excerpt_has_more_before": left > 0, "excerpt_has_more_after": right < len(text),
            })
        clusters.append({
            "index": cluster["index"], "size": cluster["size"],
            "share_pct": cluster["share_pct"], "label_terms": cluster["label_terms"],
            "co_skills": [{**co, "name": names.get(co["skill_id"], co["skill_id"])}
                          for co in cluster["co_skills"]],
            "examples": examples,
        })
    return {
        **base,
        "state": row.state,
        "k": row.k,
        "silhouette": row.silhouette,
        "sentences_used": row.sentences_used,
        "mentions_available": row.mentions_available,
        "clusters": clusters,
        "model": {"id": build.model_id, "revision": build.model_revision},
        "method": (
            f"Up to {build.params['per_skill']} sentences naming the skill, sampled by hash with "
            "at most three per employer, with the skill's own names masked, embedded with a "
            "pinned sentence model and grouped by KMeans; k chosen by cosine silhouette."
        ),
        "caveats": [
            "Groups come from the wording of sampled postings in every location; labels are "
            "frequent distinctive words, not categories checked by a person.",
        ],
    }
