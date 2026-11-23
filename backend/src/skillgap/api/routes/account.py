"""Authenticated account state and the user's optional career profile."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from skillgap.api.auth import UserId
from skillgap.api.dependencies import DatabaseSession
from skillgap.core.config import MAX_KNOWN_SKILLS, settings
from skillgap.database.models import Skill, UserPreference
from skillgap.market.roles import ROLE_BY_ID

router = APIRouter(prefix="/account", tags=["account"])
RoleFamily = Literal[
    "software_engineering",
    "data_ai",
    "infrastructure",
    "cybersecurity",
    "quality_assurance",
    "mobile_development",
]


class PreferenceInput(BaseModel):
    role_family: RoleFamily | None = None
    target_role: str | None = Field(default=None, max_length=100)
    known_skill_ids: list[str] = Field(default_factory=list, max_length=MAX_KNOWN_SKILLS)

    @model_validator(mode="after")
    def role_inside_family(self) -> "PreferenceInput":
        role = ROLE_BY_ID.get(self.target_role or "")
        if self.target_role and (role is None or role.family != self.role_family):
            raise ValueError("Choose a role inside the chosen pathway")
        return self

    @field_validator("known_skill_ids")
    @classmethod
    def unique_skill_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)) or any(not item or len(item) > 100 for item in value):
            raise ValueError("Choose distinct, valid skill IDs")
        return value


@router.get("/session")
def session(user_id: UserId) -> dict[str, object]:
    return {"user_id": user_id, "is_admin": user_id in settings.admin_clerk_user_ids}


@router.get("/preferences")
async def get_preferences(user_id: UserId, db: DatabaseSession) -> dict[str, object]:
    try:
        row = await db.get(UserPreference, user_id)
    except SQLAlchemyError as error:
        raise HTTPException(503, "Profile database unavailable") from error
    return {
        "role_family": row.role_family if row else None,
        "target_role": row.target_role if row else None,
        "known_skill_ids": row.known_skill_ids if row else [],
    }


@router.put("/preferences")
async def save_preferences(
    body: PreferenceInput, user_id: UserId, db: DatabaseSession
) -> dict[str, object]:
    try:
        if body.known_skill_ids:
            known = set(
                await db.scalars(
                    select(Skill.skill_id).where(Skill.skill_id.in_(body.known_skill_ids))
                )
            )
            if known != set(body.known_skill_ids):
                raise HTTPException(422, "One or more skills are not in the taxonomy")
        row = await db.get(UserPreference, user_id)
        if row is None:
            row = UserPreference(
                clerk_user_id=user_id,
                role_family=body.role_family,
                target_role=body.target_role,
                known_skill_ids=body.known_skill_ids,
                updated_at=datetime.now(UTC),
            )
            db.add(row)
        else:
            row.role_family = body.role_family
            row.target_role = body.target_role
            row.known_skill_ids = body.known_skill_ids
            row.updated_at = datetime.now(UTC)
        await db.commit()
    except SQLAlchemyError as error:
        await db.rollback()
        raise HTTPException(503, "Could not save your preferences") from error
    return {"role_family": row.role_family, "target_role": row.target_role,
            "known_skill_ids": row.known_skill_ids}
