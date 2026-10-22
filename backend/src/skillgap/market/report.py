"""A downloadable skills report: one month of market evidence measured against a student's skills.

Every figure comes from the trend report of an immutable extraction batch; every written
sentence is a checked explanation (template, or a writer's rewrite that passed the same
checks). The report carries the batch, taxonomy, source and writer it was built from, so the
same inputs always rebuild the same figures.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.annotation.taxonomy import SKILL_KINDS
from skillgap.core.config import settings
from skillgap.market.corpus import digest_json
from skillgap.market.explanations import CAVEATS, ROLE_LABELS, explain_skill
from skillgap.market.narrative import Writer, WriterUnavailable, explain_with_writer, resolve
from skillgap.market.statistics import skill_evidence, trend_report

REPORT_VERSION = "skills-report/v1"
TOP_SKILLS = 12
NEXT_SKILLS = 5
HIGHLIGHTS_PER_KIND = 3


def choose_period(trend: dict[str, Any], requested: str | None) -> str:
    complete: list[str] = [row["period"] for row in trend["periods"]
                           if row["total_postings"] > 0 and row["state"] == "complete"]
    if requested is not None:
        if requested not in complete:
            raise ValueError("Choose a month whose extraction is complete")
        return requested
    if not complete:
        raise ValueError("No month in this view has complete extraction yet")
    return complete[-1]


def ranked_skills(
    trend: dict[str, Any], period: str, kind: str, known_ids: list[str]
) -> list[dict[str, Any]]:
    """Skills with a measured share that month, most common first, optionally one kind only."""
    known = set(known_ids)
    rows = []
    for skill in trend["skills"]:
        row = next((item for item in skill["periods"] if item["period"] == period), None)
        if row is None or row["share_pct"] is None or row["postings_mentioning_skill"] == 0:
            continue
        if kind != "all" and skill.get("kind") != kind:
            continue
        rows.append({
            "skill_id": skill["skill_id"], "name": skill["name"], "kind": skill.get("kind"),
            "share_pct": row["share_pct"], "postings": row["postings_mentioning_skill"],
            "total_postings": row["total_postings"],
            "change_percentage_points": row["change_percentage_points"],
            "comparison_state": row["comparison_state"],
            "known": skill["skill_id"] in known,
        })
    rows.sort(key=lambda item: (-item["share_pct"], -item["postings"], item["name"]))
    return rows


def assemble_report(
    trend: dict[str, Any],
    period: str,
    kind: str,
    known_ids: list[str],
    explanations: dict[str, dict[str, Any]],
    evidence: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """The report body from already-fetched pieces; no I/O, so it is easy to verify."""
    selected = ranked_skills(trend, period, kind, known_ids)
    everything = selected if kind == "all" else ranked_skills(trend, period, "all", known_ids)
    by_id = {item["skill_id"]: item for item in everything}
    names = {skill["skill_id"]: skill["name"] for skill in trend["skills"]}
    period_row = next(row for row in trend["periods"] if row["period"] == period)
    order = [row["period"] for row in trend["periods"]]
    index = order.index(period)
    known_skills = [
        by_id.get(skill_id) or {
            "skill_id": skill_id, "name": names.get(skill_id, skill_id), "kind": None,
            "share_pct": None, "postings": 0, "known": True,
        }
        for skill_id in set(known_ids)
    ]
    known_skills.sort(key=lambda item: (item["share_pct"] is None, -(item["share_pct"] or 0),
                                        item["name"]))
    highlights = [
        {"kind": name,
         "skills": [item for item in everything if item["kind"] == name][:HIGHLIGHTS_PER_KIND]}
        for name in SKILL_KINDS
    ] if kind == "all" else []
    return {
        "period": period,
        "previous_period": order[index - 1] if index else None,
        "summary": {
            "total_postings": period_row["total_postings"],
            "sample_sufficient": period_row["sample_sufficient"],
            "skills_observed": len(selected),
            "known_observed": sum(item["known"] for item in selected),
            "without_tracked_skills_pct": period_row.get("without_tracked_skills_pct"),
        },
        "next_skills": [
            {**item, "explanation": explanations[item["skill_id"]],
             "evidence": evidence.get(item["skill_id"], [])}
            for item in selected if not item["known"] and item["skill_id"] in explanations
        ],
        "top_skills": selected[:TOP_SKILLS],
        "kind_highlights": [group for group in highlights if group["skills"]],
        "known_skills": known_skills,
    }


async def build_report(
    session: AsyncSession,
    batch_id: str,
    *,
    known_ids: list[str],
    role: str | None = None,
    country: str | None = None,
    period: str | None = None,
    kind: str = "all",
    writer: Writer | None = None,
) -> dict[str, Any]:
    if kind != "all" and kind not in SKILL_KINDS:
        raise ValueError("Unknown skill type")
    trend = await trend_report(session, batch_id, role=role, country=country)
    await session.commit()
    chosen = choose_period(trend, period)
    active: Writer = writer or settings.explanation_writer
    explanations: dict[str, dict[str, Any]] = {}
    evidence: dict[str, list[dict[str, Any]]] = {}
    unknown = [item for item in ranked_skills(trend, chosen, kind, known_ids) if not item["known"]]
    for item in unknown[:NEXT_SKILLS]:
        template = explain_skill(trend, item["skill_id"], chosen)
        explanations[item["skill_id"]] = await explain_with_writer(
            session, trend, template, active
        )
        evidence[item["skill_id"]] = await skill_evidence(
            session, batch_id, item["skill_id"], period=chosen, role=role, country=country,
            limit=2,
        )
    try:
        _, model = resolve(active)
    except WriterUnavailable:
        model = None
    inputs = {"version": REPORT_VERSION, "batch_id": batch_id, "role": role, "country": country,
              "period": chosen, "kind": kind, "known_skill_ids": sorted(known_ids),
              "writer": active, "writer_model": model}
    return {
        "report_id": digest_json(inputs)[:16],
        "version": REPORT_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "filters": {
            "role": role, "role_label": ROLE_LABELS.get(role or "", "all digital-tech pathways"),
            "country": country, "kind": kind,
        },
        "provenance": {
            "batch_id": batch_id, "corpus_id": trend["corpus_id"],
            "source_url": trend["source_url"], "source_version": trend["source_version"],
            "taxonomy_version": trend["extraction_config"].get("taxonomy_version"),
            "extraction_method": trend["extraction_config"].get("method"),
            "data_start": trend["data_start"], "data_end_exclusive": trend["data_end_exclusive"],
            "writer": active, "writer_model": model,
        },
        "definition": trend["percentage_definition"],
        "limitations": trend["limitations"],
        "caveats": CAVEATS,
        **assemble_report(trend, chosen, kind, known_ids, explanations, evidence),
    }
