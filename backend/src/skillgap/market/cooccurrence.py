"""Skills named together in a pathway's postings (ADR 0002, component C).

*Learn alongside*: for a known skill k and a candidate s, the conditional share
P(s | k) = postings naming both / postings naming k, kept only when its lift over s's own
pooled share is above 1. It describes postings; it is not a prerequisite order or a learning
path. Counts are per pathway across all locations, pooled over the batch's months.

The ADR's *alternatives* (similar co-occurrence profiles, seldom together) failed its manual
check on this corpus: postings list real alternatives together ("AWS, Azure or GCP"), so
they are not offered. See ADR 0002.
"""

import hashlib
import random
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from itertools import combinations
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import (
    MarketPostingSkillSet,
    MarketSkillPair,
    MarketSkillPairBuild,
)
from skillgap.market.skill_sets import ensure_skill_sets

MIN_PAIR_POSTINGS = 3
MIN_SUPPORT = 30
ALONGSIDE_LIMIT = 5
Method = Literal["max", "mean"]
Pairs = dict[tuple[str, str], int]


def pair_key(first: str, second: str) -> tuple[str, str]:
    return (first, second) if first < second else (second, first)


async def ensure_pairs(session: AsyncSession, batch_id: str) -> int:
    """Count pairs per pathway once per completed batch; returns the stored pair count."""
    built = await session.get(MarketSkillPairBuild, batch_id)
    if built is not None:
        return built.pair_count
    await ensure_skill_sets(session, batch_id)
    sets = MarketPostingSkillSet
    first = func.unnest(sets.skill_ids).table_valued("id").render_derived(name="first")
    second = func.unnest(sets.skill_ids).table_valued("id").render_derived(name="second")
    counted = (
        select(sets.batch_id, sets.role_family, first.c.id, second.c.id, func.count())
        .select_from(sets)
        .join(first, first.c.id.is_not(None))
        .join(second, first.c.id < second.c.id)
        .where(sets.batch_id == batch_id)
        .group_by(sets.batch_id, sets.role_family, first.c.id, second.c.id)
        .having(func.count() >= MIN_PAIR_POSTINGS)
    )
    await session.execute(
        insert(MarketSkillPair)
        .from_select(["batch_id", "role_family", "skill_a", "skill_b", "postings"], counted)
        .on_conflict_do_nothing()
    )
    count = await session.scalar(
        select(func.count()).select_from(MarketSkillPair)
        .where(MarketSkillPair.batch_id == batch_id)
    )
    await session.execute(
        insert(MarketSkillPairBuild)
        .values(batch_id=batch_id, pair_count=count, minimum_postings=MIN_PAIR_POSTINGS,
                built_at=datetime.now(UTC))
        .on_conflict_do_nothing()
    )
    await session.commit()
    return int(count or 0)


async def load_pairs(session: AsyncSession, batch_id: str, role: str) -> Pairs:
    await ensure_pairs(session, batch_id)
    rows = await session.execute(
        select(MarketSkillPair.skill_a, MarketSkillPair.skill_b, MarketSkillPair.postings)
        .where(MarketSkillPair.batch_id == batch_id, MarketSkillPair.role_family == role)
    )
    return {(first, second): postings for first, second, postings in rows}


def alongside_scores(
    known: Iterable[str], pairs: Pairs, postings: dict[str, int], total: int,
    *, method: Method = "max", min_support: int = MIN_SUPPORT,
) -> dict[str, tuple[float, str | None]]:
    """Candidate -> (score, the known skill behind it). Known skills are not candidates."""
    anchors = [skill for skill in set(known) if postings.get(skill, 0) >= min_support]
    scores: dict[str, tuple[float, str | None]] = {}
    for candidate, count in postings.items():
        if candidate in anchors or candidate in known or count < min_support or not anchors:
            continue
        base = count / total
        shares = [
            (pairs.get(pair_key(anchor, candidate), 0) / postings[anchor], anchor)
            for anchor in anchors
        ]
        if method == "mean":
            mean = sum(share for share, _ in shares) / len(shares)
            scores[candidate] = (mean if mean > base else 0.0, None)
            continue
        lifted = [(share, anchor) for share, anchor in shares if share > base]
        scores[candidate] = max(lifted) if lifted else (0.0, None)
    return scores


def learn_alongside(
    known: list[str], pairs: Pairs, postings: dict[str, int], total: int,
    skills: dict[str, dict[str, Any]], *, limit: int = ALONGSIDE_LIMIT,
) -> list[dict[str, Any]]:
    scores = alongside_scores(known, pairs, postings, total)
    ranked = sorted(
        ((score, anchor, skill) for skill, (score, anchor) in scores.items() if anchor),
        key=lambda row: (-row[0], -postings[row[2]], row[2]),
    )[:limit]
    return [
        {
            "skill_id": skill,
            "name": skills[skill]["name"],
            "kind": skills[skill].get("kind"),
            "with_skill_id": anchor,
            "with_skill": skills[anchor]["name"],
            "both_postings": pairs.get(pair_key(anchor, skill), 0),
            "with_postings": postings[anchor],
            "conditional_pct": round(100 * score, 2),
            "share_pct": round(100 * postings[skill] / total, 2),
            "lift": round(score / (postings[skill] / total), 2),
        }
        for score, anchor, skill in ranked
        if anchor is not None
    ]


# ---- offline evaluation: does co-occurrence beat "popular minus known"? -------------------


def is_test_posting(posting_key: str) -> bool:
    return int(posting_key[:8], 16) % 5 == 0


def evaluate_alongside(
    skill_sets: dict[str, list[str]], *, k: int = 5, cases: int = 2000, seed: int = 20261023,
) -> dict[str, Any]:
    """Hold out one skill per test posting; hit@k for popularity, max and mean.

    Pairs and popularity are counted on training postings only (a fifth of postings,
    chosen by key, are test postings), so no test posting informs its own ranking.
    """
    train = [skills for key, skills in skill_sets.items() if not is_test_posting(key)]
    test = sorted(key for key, skills in skill_sets.items()
                  if is_test_posting(key) and len(set(skills)) >= 3)
    postings: Counter[str] = Counter(skill for skills in train for skill in set(skills))
    pairs: Counter[tuple[str, str]] = Counter(
        pair for skills in train for pair in combinations(sorted(set(skills)), 2))
    total = len(train)
    pair_counts, skill_counts = dict(pairs), dict(postings)
    rng = random.Random(seed)
    sample = test if len(test) <= cases else rng.sample(test, cases)
    popular = [skill for skill, count in postings.most_common() if count >= MIN_SUPPORT]
    hits = {"popularity": 0, "max": 0, "mean": 0}
    for key in sample:
        skills = sorted(set(skill_sets[key]))
        hidden = skills[int(hashlib.sha256(key.encode()).hexdigest(), 16) % len(skills)]
        known = [skill for skill in skills if skill != hidden]
        baseline = [skill for skill in popular if skill not in known][:k]
        hits["popularity"] += hidden in baseline
        for method in ("max", "mean"):
            scores = alongside_scores(known, pair_counts, skill_counts, total, method=method)
            ranked = sorted(scores, key=lambda skill: (-scores[skill][0], -postings[skill], skill))
            hits[method] += hidden in ranked[:k]
    return {
        "k": k,
        "test_cases": len(sample),
        "train_postings": total,
        "hit_rate": {method: round(count / len(sample), 4) if sample else None
                     for method, count in hits.items()},
        "split": "posting_key[:8] as hex mod 5 == 0 is test; pairs and counts from the rest",
    }
