"""Which pathways and roles a student's skills most resemble (ADR 0002, component D).

Cosine similarity between the student's skills (a 0/1 vector) and each pooled profile
(skill shares). Family labels come from title rules and role labels from title rules and
JobBERT, so the claim is "your skills most resemble postings in X", never career fit.
"""

import importlib
import math
from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import MarketRoleProfile
from skillgap.market.cooccurrence import is_test_posting
from skillgap.market.explanations import ROLE_LABELS
from skillgap.market.gap import TOP_N, minimum_skill_support
from skillgap.market.pathway_model import classify, load_pathway_model
from skillgap.market.profiles import pooled_profile
from skillgap.market.role_store import ensure_role_profiles
from skillgap.market.roles import MIN_ROLE_POSTINGS, ROLE_BY_ID
from skillgap.market.skill_coverage import (
    SkillGroupCoverage,
    group_skill_coverage,
    skill_categories,
)
from skillgap.market.statistics import trend_report

SHARED_SHOWN = 5


def role_skill_coverage(
    known: set[str], counts: Counter[str], total: int, categories: dict[str, str]
) -> list[SkillGroupCoverage]:
    """Group the same all-types, top-N role skills used in the gap report."""
    minimum = minimum_skill_support(total)
    top = sorted((skill for skill in counts if counts[skill] >= minimum),
                 key=lambda skill: (-counts[skill], skill))[:TOP_N]
    return group_skill_coverage(((skill, skill in known) for skill in top), categories)


def similarity(known: set[str], shares: dict[str, float]) -> float:
    """Cosine between a 0/1 skill vector and a share vector."""
    norm = math.sqrt(sum(value * value for value in shares.values()))
    if not known or not norm:
        return 0.0
    return sum(shares.get(skill, 0.0) for skill in known) / (math.sqrt(len(known)) * norm)


def rank_targets(
    known_ids: list[str], profiles: list[dict[str, Any]], names: dict[str, str]
) -> list[dict[str, Any]]:
    known = set(known_ids)
    ranked = []
    for profile in profiles:
        shares = profile["shares"]
        shared = sorted((skill for skill in known if shares.get(skill)),
                        key=lambda skill: (-shares[skill], skill))
        ranked.append({
            **{key: value for key, value in profile.items() if key != "shares"},
            "similarity": round(similarity(known, shares), 4),
            "shared_skills": [names.get(skill, skill) for skill in shared[:SHARED_SHOWN]],
            "shared_count": len(shared),
        })
    ranked.sort(key=lambda item: (-item["similarity"], item["label"]))
    return ranked


async def nearest_targets(
    session: AsyncSession, batch_id: str, known_ids: list[str]
) -> dict[str, Any]:
    profiles: list[dict[str, Any]] = []
    names: dict[str, str] = {}
    taxonomy_version = None
    for family in ROLE_LABELS:
        trend = await trend_report(session, batch_id, role=family)
        taxonomy_version = trend["extraction_config"].get("taxonomy_version")
        profile = pooled_profile(trend)
        if profile["state"] != "complete":
            continue
        names.update({item["skill_id"]: item["name"] for item in profile["skills"]})
        profiles.append({
            "kind": "pathway", "family": family, "target_role": None,
            "label": ROLE_LABELS[family], "postings": profile["total_postings"],
            "shares": {item["skill_id"]: item["postings"] / profile["total_postings"]
                       for item in profile["skills"]},
        })
    await session.commit()
    version = await ensure_role_profiles(session, batch_id)
    if version:
        known = set(known_ids)
        categories = await skill_categories(session, taxonomy_version) if known else {}
        totals: Counter[str] = Counter()
        counts: dict[str, Counter[str]] = defaultdict(Counter)
        for row in await session.scalars(
            select(MarketRoleProfile).where(MarketRoleProfile.batch_id == batch_id,
                                            MarketRoleProfile.role_version == version)
        ):
            totals[row.role_id] += row.total_postings
            counts[row.role_id].update(row.skill_counts)
        for role_id, total in totals.items():
            role = ROLE_BY_ID.get(role_id)
            if role is None or total < MIN_ROLE_POSTINGS:
                continue
            profiles.append({
                "kind": "role", "family": role.family, "target_role": role_id,
                "label": role.name, "postings": total,
                "shares": {skill: count / total for skill, count in counts[role_id].items()},
                "skill_coverage": role_skill_coverage(known, counts[role_id], total, categories),
            })
    classifier = classify(await load_pathway_model(session, batch_id), known_ids, names,
                          dict(ROLE_LABELS))
    return {
        "role_version": version,
        "targets": rank_targets(known_ids, profiles, names) if known_ids else [],
        "classifier": classifier,
        "method": (
            "Cosine similarity between the skills you marked and how often each skill is named "
            "in a pathway's or role's postings, pooled over every complete month. Pathways come "
            "from title rules and roles from titles automatically, so this says which postings "
            "your skills most resemble, not which career fits you."
        ),
    }


# ---- offline comparison: nearest profile against logistic regression ---------------------


def evaluate_nearest(
    postings: list[tuple[str, str, list[str]]], *, seed: int = 20261023
) -> dict[str, Any]:
    """Macro-F1 for predicting a posting's family from its skills, on held-out postings.

    `postings` holds (posting_key, family, skill_ids); postings naming no skill are left out.
    The split is the co-occurrence one (key[:8] as hex mod 5 == 0 is test).
    """
    metrics = importlib.import_module("sklearn.metrics")
    linear = importlib.import_module("sklearn.linear_model")
    feature_extraction = importlib.import_module("sklearn.feature_extraction")
    rows = [(key, family, sorted(set(skills))) for key, family, skills in postings if skills]
    train = [row for row in rows if not is_test_posting(row[0])]
    test = [row for row in rows if is_test_posting(row[0])]
    families = sorted({family for _, family, _ in rows})

    sizes = Counter(family for _, family, _ in train)
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for _, family, skills in train:
        counts[family].update(skills)
    shares = {family: {skill: n / sizes[family] for skill, n in counts[family].items()}
              for family in families}
    truth = [family for _, family, _ in test]
    cosine = [max(families, key=lambda family: similarity(set(skills), shares[family]))
              for _, _, skills in test]

    vectoriser = feature_extraction.DictVectorizer()
    features = vectoriser.fit_transform([dict.fromkeys(skills, 1) for _, _, skills in train])
    model = linear.LogisticRegression(max_iter=2000, C=1.0, random_state=seed)
    model.fit(features, [family for _, family, _ in train])
    regression = list(model.predict(
        vectoriser.transform([dict.fromkeys(skills, 1) for _, _, skills in test])))

    def scores(predicted: list[str]) -> dict[str, Any]:
        return {
            "macro_f1": round(float(metrics.f1_score(truth, predicted, average="macro")), 4),
            "accuracy": round(float(metrics.accuracy_score(truth, predicted)), 4),
            "per_family_f1": dict(zip(families, (
                round(float(value), 4) for value in
                metrics.f1_score(truth, predicted, average=None, labels=families)), strict=True)),
            "confusion": {
                "labels": families,
                "matrix": metrics.confusion_matrix(truth, predicted, labels=families).tolist(),
            },
        }

    return {
        "train_postings": len(train),
        "test_postings": len(test),
        "majority_share": round(max(Counter(truth).values()) / len(truth), 4) if truth else None,
        "cosine_profile": scores(cosine),
        "logistic_regression": scores(regression),
        "labels": "title_rules_v1 families; predicting them from skills reproduces those rules",
    }

