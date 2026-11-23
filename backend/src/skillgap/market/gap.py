"""A student's skills against their target pathway's pooled profile (ADR 0002, B, C and E).

Coverage is overlap with the skills postings name most often. It does not measure
readiness or competence. Posting-level matches are evidence of how employers describe the
role; the postings are dated and may be closed, so they are never presented as openings.
"""

from datetime import UTC, datetime
from math import ceil
from typing import Any

from sqlalchemy import String, case, cast, func, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import MarketPosting, MarketPostingRole, MarketPostingSkillSet
from skillgap.market.cooccurrence import learn_alongside, load_pairs
from skillgap.market.corpus import digest_json
from skillgap.market.explanations import CAVEATS, ROLE_LABELS
from skillgap.market.profiles import pooled_profile
from skillgap.market.role_store import role_trend
from skillgap.market.roles import MIN_ROLE_POSTINGS, ROLE_BY_ID
from skillgap.market.skill_coverage import group_skill_coverage, skill_categories
from skillgap.market.skill_sets import ensure_skill_sets
from skillgap.market.statistics import trend_report
from skillgap.taxonomy.wikidata_store import broader_map

GAP_VERSION = "skills-gap/v2"
TOP_N = 30
MIN_SKILL_POSTINGS = 30
SMALL_COHORT_SKILL_SHARE = 0.15
COVERAGE_THRESHOLDS = (50, 70, 90)
EXAMPLE_POSTINGS = 3
# An example that names one skill the student knows is "100% covered" but says little.
MIN_EXAMPLE_SKILLS = 3


def minimum_skill_support(total_postings: int) -> int:
    # Keep the floor at 30 for large cohorts and use roughly 15% for small ones.
    return min(MIN_SKILL_POSTINGS, max(1, ceil(total_postings * SMALL_COHORT_SKILL_SHARE)))


def latest_change(skill: dict[str, Any]) -> dict[str, Any] | None:
    """The most recent valid month-on-month change, kept as secondary temporal context."""
    for row in reversed(skill["periods"]):
        if row.get("comparison_state") == "comparable":
            return {"period": row["period"], "points": row["change_percentage_points"]}
    return None


def assemble_gap(
    trend: dict[str, Any],
    known_ids: list[str],
    kind: str,
    *,
    top_n: int = TOP_N,
    narrower_of: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Coverage and gaps from the pooled profile; no I/O, so it is easy to verify.

    `narrower_of` maps a broad skill to narrower skills (ADR 0003). A missing broad skill that
    a known narrower skill points to is marked `via_related` but stays a gap: related coverage
    is reported beside direct coverage, never merged into it.
    """
    profile = pooled_profile(trend)
    known = set(known_ids)
    narrower_of = narrower_of or {}
    # An absolute floor of 30 excludes every skill in a valid but narrow cohort
    # (for example, 44 Kenya postings). Keep 30 for larger cohorts and require
    # roughly 15% support when fewer than 200 postings are selected.
    minimum_skill_postings = minimum_skill_support(profile["total_postings"])
    changes = {skill["skill_id"]: latest_change(skill) for skill in trend["skills"]}
    names = {skill["skill_id"]: skill["name"] for skill in trend["skills"]}
    rows = [
        {
            **item,
            "known": item["skill_id"] in known,
            "latest_change": changes.get(item["skill_id"]),
            "via_related": [] if item["skill_id"] in known else [
                {"skill_id": skill_id, "name": names.get(skill_id, skill_id)}
                for skill_id in narrower_of.get(item["skill_id"], [])
                if skill_id in known
            ],
        }
        for item in profile["skills"]
        if (kind == "all" or item["kind"] == kind)
        and item["postings"] >= minimum_skill_postings
    ]
    measured = profile["state"] == "complete"
    top = rows[:top_n] if measured else []
    covered = [item for item in top if item["known"]]
    related = [item for item in top if item["via_related"]]
    top_share = sum(item["share_pct"] for item in top)
    by_id = {item["skill_id"]: item for item in profile["skills"]}
    in_top = {item["skill_id"] for item in top}
    other_known = [
        {**by_id[skill_id], "known": True} if skill_id in by_id
        else {"skill_id": skill_id, "name": names.get(skill_id, skill_id), "kind": None,
              "postings": 0, "share_pct": None, "known": True}
        for skill_id in sorted(known - in_top)
    ]
    other_known.sort(key=lambda item: (-item["postings"], item["name"]))
    return {
        "profile": {key: value for key, value in profile.items() if key != "skills"},
        "coverage": {
            "covered": len(covered),
            "top_n": len(top),
            "minimum_skill_postings": minimum_skill_postings,
            "pct": round(100 * len(covered) / len(top), 2) if top else None,
            "share_weighted_pct": (
                round(100 * sum(item["share_pct"] for item in covered) / top_share, 2)
                if top_share else None
            ),
            "via_related": len(related),
            "with_related_pct": (
                round(100 * (len(covered) + len(related)) / len(top), 2) if top else None
            ),
            "with_related_share_weighted_pct": (
                round(100 * sum(item["share_pct"] for item in covered + related) / top_share, 2)
                if top_share else None
            ),
        } if measured else None,
        "top_skills": top,
        "gaps": [item for item in top if not item["known"]],
        "other_known": other_known,
    }


async def posting_match(
    session: AsyncSession,
    batch_id: str,
    corpus_id: str,
    role: str,
    country: str | None,
    known_ids: list[str],
    names: dict[str, str],
    *,
    target_role: str | None = None,
    role_version: str | None = None,
) -> dict[str, Any]:
    """How many target postings the student's skills cover, and a few examples (E)."""
    await ensure_skill_sets(session, batch_id)
    # One pass over the target's postings; bands and examples are chosen here, not in SQL.
    sets = MarketPostingSkillSet
    named = func.cardinality(sets.skill_ids)
    member = func.unnest(sets.skill_ids).table_valued("id").render_derived(name="member")
    matched = case(
        # Most postings share no skill with the student; skip counting those.
        (sets.skill_ids.overlap(cast(known_ids, ARRAY(String))),
         select(func.count()).select_from(member).where(member.c.id.in_(known_ids))
         .scalar_subquery()),
        else_=0,
    )
    conditions = [sets.batch_id == batch_id, sets.role_family == role, named > 0]
    if country:
        conditions.append(sets.country.is_(None) if country == "Unknown"
                          else sets.country == country)
    query = (
        select(sets.posting_key, named.label("named"), matched.label("matched"),
               MarketPosting.posted_at)
        .join(MarketPosting, (MarketPosting.corpus_id == corpus_id)
              & (MarketPosting.posting_key == sets.posting_key))
        .where(*conditions)
    )
    if target_role:
        query = query.join(MarketPostingRole, (MarketPostingRole.corpus_id == corpus_id)
                           & (MarketPostingRole.posting_key == sets.posting_key)
                           & (MarketPostingRole.role_version == role_version)
                           & (MarketPostingRole.role_id == target_role))
    rows = (await session.execute(query)).all()
    eligible = len(rows)
    counts = [eligible] + [
        sum(1 for row in rows if row.matched * 100 >= threshold * row.named)
        for threshold in COVERAGE_THRESHOLDS
    ]
    candidates = [row for row in rows if row.named >= MIN_EXAMPLE_SKILLS and row.matched > 0]
    candidates.sort(key=lambda row: row.posting_key)
    candidates.sort(key=lambda row: (row.matched / row.named, row.named, row.posted_at),
                    reverse=True)
    ranked = [(row.posting_key, row.named, row.matched) for row in candidates[:EXAMPLE_POSTINGS]]
    postings = {
        row.posting_key: row for row in await session.scalars(
            select(MarketPosting).where(
                MarketPosting.corpus_id == corpus_id,
                MarketPosting.posting_key.in_([key for key, _, _ in ranked]),
            )
        )
    } if ranked else {}
    skill_sets = {
        key: skill_ids for key, skill_ids in await session.execute(
            select(MarketPostingSkillSet.posting_key, MarketPostingSkillSet.skill_ids).where(
                MarketPostingSkillSet.batch_id == batch_id,
                MarketPostingSkillSet.posting_key.in_([key for key, _, _ in ranked]),
            )
        )
    } if ranked else {}
    known = set(known_ids)
    examples = []
    for posting_key, named_count, matched_count in ranked:
        posting = postings[posting_key]
        ids = set(skill_sets[posting_key])
        examples.append({
            "posting_key": posting_key,
            "title": posting.title,
            "company": posting.company,
            "source_url": posting.source_url,
            "posted_at": posting.posted_at.isoformat(),
            "country": posting.country,
            "named_skills": named_count,
            "covered_pct": round(100 * matched_count / named_count, 2),
            "covered": sorted((names.get(i, i) for i in ids & known), key=str.casefold),
            "missing": sorted((names.get(i, i) for i in ids - known), key=str.casefold),
        })
    return {
        "postings_with_tracked_skills": eligible,
        "thresholds": [
            {"at_least_pct": threshold, "postings": count,
             "share_pct": round(100 * count / eligible, 2) if eligible else None}
            for threshold, count in zip(COVERAGE_THRESHOLDS, counts[1:], strict=True)
        ],
        "examples": examples,
        "definition": (
            "For each posting naming at least one tracked skill: the share of its named skills "
            "you marked. Postings naming no tracked skill are left out of this figure only."
        ),
        "example_rule": (
            f"Examples name at least {MIN_EXAMPLE_SKILLS} tracked skills and are ordered by "
            "how many of them you cover. They are dated and may be closed."
        ),
    }


async def related_skills(
    session: AsyncSession, batch_id: str, role: str, known_ids: list[str]
) -> dict[str, Any]:
    """Learn-alongside suggestions (C), per pathway.

    Pair counts cover all locations, so the pathway's all-location report supplies the
    denominators even when the page is filtered to one country.
    """
    trend = await trend_report(session, batch_id, role=role)
    await session.commit()
    profile = pooled_profile(trend)
    postings = {item["skill_id"]: item["postings"] for item in profile["skills"]}
    skills = {item["skill_id"]: item for item in profile["skills"]}
    pairs = await load_pairs(session, batch_id, role)
    total = profile["total_postings"]
    return {
        "items": learn_alongside(known_ids, pairs, postings, total, skills),
        "scope": f"{ROLE_LABELS[role]} postings in every location, over the same months",
        "method": (
            "For each skill you marked, the share of postings naming it that also name the "
            "suggestion; kept only when that is above the suggestion's overall share. The "
            "strongest of your skills is shown. Chosen over popularity by a held-out hit@5 "
            "check; not a prerequisite order."
        ),
    }


async def build_gap(
    session: AsyncSession,
    batch_id: str,
    *,
    role: str,
    country: str | None,
    kind: str,
    known_ids: list[str],
    target_role: str | None = None,
    include_skill_groups: bool = False,
) -> dict[str, Any]:
    specific = ROLE_BY_ID.get(target_role or "")
    if target_role and (specific is None or specific.family != role):
        raise ValueError("That role is not part of the chosen pathway")
    if specific:
        # Roles split families further, so role views pool every location.
        country = None
        trend = await role_trend(session, batch_id, specific.role_id)
    else:
        trend = await trend_report(session, batch_id, role=role, country=country)
        await session.commit()
    taxonomy_version = trend["extraction_config"].get("taxonomy_version")
    relations, narrower_of = (
        await broader_map(session, taxonomy_version) if taxonomy_version else (None, {})
    )
    body = assemble_gap(trend, known_ids, kind, narrower_of=narrower_of)
    if include_skill_groups and body["top_skills"]:
        measured = [(item["skill_id"], item["known"]) for item in body["top_skills"]]
        categories = await skill_categories(session, taxonomy_version, (key for key, _ in measured))
        body["skill_coverage"] = group_skill_coverage(measured, categories)
    if specific and body["profile"]["total_postings"] < MIN_ROLE_POSTINGS:
        raise ValueError(f"{specific.name} has fewer than {MIN_ROLE_POSTINGS} postings")
    match = None
    alongside = None
    if body["coverage"] is not None and known_ids:
        names = {skill["skill_id"]: skill["name"] for skill in trend["skills"]}
        match = await posting_match(
            session, batch_id, trend["corpus_id"], role, country, known_ids, names,
            target_role=specific.role_id if specific else None,
            role_version=trend.get("role_version"))
        alongside = await related_skills(session, batch_id, role, known_ids)
    inputs = {"version": GAP_VERSION, "batch_id": batch_id, "role": role, "country": country,
              "target_role": target_role, "role_version": trend.get("role_version"),
              "kind": kind, "known_skill_ids": sorted(known_ids)}
    return {
        "gap_id": digest_json(inputs)[:16],
        "version": GAP_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "filters": {"role": role, "role_label": ROLE_LABELS[role], "country": country,
                    "kind": kind, "target_role": specific and specific.role_id,
                    "target_role_label": specific and specific.name,
                    "role_version": trend.get("role_version")},
        **body,
        "posting_match": match,
        "alongside": alongside,
        "provenance": {
            "batch_id": batch_id, "corpus_id": trend["corpus_id"],
            "source_url": trend["source_url"], "source_version": trend["source_version"],
            "taxonomy_version": taxonomy_version,
            "extraction_method": trend["extraction_config"].get("method"),
            "relations": relations,
            "data_start": trend["data_start"], "data_end_exclusive": trend["data_end_exclusive"],
        },
        "caveats": [
            *CAVEATS,
            "Coverage compares your marked skills with the skills these postings name most "
            "often; it does not measure readiness or competence.",
            *(["A skill enters this comparison when at least "
               f"{body['coverage']['minimum_skill_postings']} postings in the selected view "
               "name it."] if body["coverage"] is not None else []),
            *(["A gap marked as related is a broader skill that a skill you marked belongs to, "
               "according to Wikidata; it still counts as a gap in the main coverage figure."]
              if relations else []),
            *(["Roles come from job titles automatically and have not yet been checked "
               "against a reviewed sample; role views include every location."]
              if specific else []),
        ],
        "limitations": trend["limitations"],
    }
