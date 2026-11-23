"""Skill groups shared by the role radar and the PDF summary."""

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import Skill

SKILL_GROUPS = (
    ("programming", "Programming"),
    ("data", "Data"),
    ("infrastructure", "Infrastructure"),
    ("security", "Networks & security"),
    ("delivery", "Delivery & testing"),
    ("other", "Other"),
)

GROUP_BY_CATEGORY = {
    "Languages": "programming",
    "Web and mobile": "programming",
    "Web frameworks": "programming",
    "Backend frameworks": "programming",
    "Data and AI": "data",
    "Databases": "data",
    "Cloud and systems": "infrastructure",
    "Networks and security": "security",
    "Delivery and testing": "delivery",
    "Development tools and methods": "delivery",
    "Project and service management": "delivery",
}


class SkillGroupCoverage(TypedDict):
    group: str
    marked: int
    total: int


async def skill_categories(
    session: AsyncSession, taxonomy_version: str | None, skill_ids: Iterable[str] | None = None
) -> dict[str, str]:
    if not taxonomy_version:
        return {}
    statement = select(Skill.skill_id, Skill.category).where(
        Skill.taxonomy_version == taxonomy_version)
    if skill_ids is not None:
        statement = statement.where(Skill.skill_id.in_(list(skill_ids)))
    rows = await session.execute(statement)
    return {skill_id: category for skill_id, category in rows}


def group_skill_coverage(
    skills: Iterable[tuple[str, bool]], categories: Mapping[str, str]
) -> list[SkillGroupCoverage]:
    totals: Counter[str] = Counter()
    marked: Counter[str] = Counter()
    for skill_id, is_marked in skills:
        group = GROUP_BY_CATEGORY.get(categories.get(skill_id, ""), "other")
        totals[group] += 1
        marked[group] += int(is_marked)
    return [{"group": group, "marked": marked[group], "total": totals[group]}
            for group, _ in SKILL_GROUPS if totals[group]]
