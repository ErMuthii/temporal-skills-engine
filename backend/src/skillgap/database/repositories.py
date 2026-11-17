"""Query verified vacancies and persist immutable extraction histories."""

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import ExtractionRun, SkillMention, Vacancy
from skillgap.extraction.engine import ExtractionResult


class WorkflowRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_vacancies(self, limit: int, offset: int) -> list[dict[str, Any]]:
        result = await self.session.scalars(
            select(Vacancy)
            .where(
                Vacancy.tech_relevance == "yes",
                Vacancy.exact_duplicate_of.is_(None),
                Vacancy.partition.in_(["development", "train_pool"]),
            )
            .order_by(Vacancy.vacancy_key)
            .limit(limit)
            .offset(offset)
        )
        return [
            {
                "vacancy_key": row.vacancy_key,
                "title": row.title,
                "partition": row.partition,
                "observed_at": row.canonical["observed_at"],
            }
            for row in result
        ]

    async def vacancy(self, key: str) -> Vacancy | None:
        row = await self.session.get(Vacancy, key)
        if (
            row is None
            or row.tech_relevance != "yes"
            or row.exact_duplicate_of
            or row.partition not in {"development", "train_pool"}
        ):
            return None
        if hashlib.sha256(row.description_text.encode()).hexdigest() != row.source_text_hash:
            raise ValueError("Stored vacancy text has changed")
        return row

    async def save_run(self, vacancy: Vacancy, result: ExtractionResult) -> dict[str, Any]:
        if result.source_text_hash != vacancy.source_text_hash:
            raise ValueError("Extraction result does not match its source")
        previous_end = 0
        for mention in result.mentions:
            if (
                vacancy.description_text[mention.start_char : mention.end_char] != mention.surface
                or mention.start_char < previous_end
            ):
                raise ValueError("Extraction result has invalid source spans")
            previous_end = mention.end_char
        run = ExtractionRun(
            run_id=str(uuid4()),
            vacancy_key=vacancy.vacancy_key,
            created_at=datetime.now(UTC),
            method=result.method,
            source_text_hash=result.source_text_hash,
            metadata_json=result.model_dump(mode="json", exclude={"mentions"}),
        )
        self.session.add(run)
        await self.session.flush()
        self.session.add_all(
            [
                SkillMention(
                    run_id=run.run_id,
                    start_char=row.start_char,
                    end_char=row.end_char,
                    surface=row.surface,
                    skill_id=row.skill_id,
                    taxonomy_version=result.taxonomy_version,
                    model_score=row.model_score,
                    prediction=row.model_dump(mode="json"),
                )
                for row in result.mentions
            ]
        )
        await self.session.commit()
        return await self.run_payload(run)

    async def run_payload(self, run: ExtractionRun) -> dict[str, Any]:
        mentions = await self.session.scalars(
            select(SkillMention)
            .where(SkillMention.run_id == run.run_id)
            .order_by(SkillMention.start_char)
        )
        return {
            **run.metadata_json,
            "run_id": run.run_id,
            "vacancy_key": run.vacancy_key,
            "created_at": run.created_at.isoformat(),
            "state": "completed",
            "mentions": [row.prediction for row in mentions],
        }

    async def runs(self, key: str, limit: int = 20) -> list[dict[str, Any]]:
        runs = await self.session.scalars(
            select(ExtractionRun)
            .where(ExtractionRun.vacancy_key == key)
            .order_by(ExtractionRun.created_at.desc())
            .limit(limit)
        )
        return [await self.run_payload(run) for run in runs]
