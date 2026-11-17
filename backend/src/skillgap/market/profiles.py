"""Pooled-cohort skill profiles: one share per skill over every complete month (ADR 0002).

A posting belongs to exactly one month, so summing distinct monthly posting counts gives
distinct postings over the window. The monthly report's rules carry over: a figure is
withheld unless every month with postings has complete extraction and the pooled filter
has at least the minimum sample.
"""

from typing import Any


def pooled_profile(trend: dict[str, Any], *, minimum_sample: int = 30) -> dict[str, Any]:
    months = [row for row in trend["periods"] if row["total_postings"] > 0]
    total = sum(row["total_postings"] for row in months)
    incomplete = [row["period"] for row in months if row["state"] != "complete"]
    state = (
        "no_data" if not months
        else "partial" if incomplete
        else "insufficient_sample" if total < minimum_sample
        else "complete"
    )
    measured = state == "complete"
    skills = []
    for skill in trend["skills"]:
        postings = sum(row["postings_mentioning_skill"] for row in skill["periods"])
        if postings == 0:
            continue
        skills.append({
            "skill_id": skill["skill_id"],
            "name": skill["name"],
            "kind": skill.get("kind"),
            "postings": postings,
            "share_pct": round(100 * postings / total, 4) if measured else None,
        })
    skills.sort(key=lambda item: (-item["postings"], item["skill_id"]))
    without = sum(row.get("postings_without_tracked_skills") or 0 for row in months)
    return {
        "state": state,
        "window": {
            "periods": [row["period"] for row in months],
            "start": months[0]["period"] if months else None,
            "end": months[-1]["period"] if months else None,
        },
        "incomplete_periods": incomplete,
        "total_postings": total,
        "without_tracked_skills_pct": round(100 * without / total, 2) if measured else None,
        "minimum_sample": minimum_sample,
        "skills": skills,
        "percentage_definition": (
            "100 × distinct eligible postings naming the skill in the window / "
            "all eligible postings in the window and filters"
        ),
    }
