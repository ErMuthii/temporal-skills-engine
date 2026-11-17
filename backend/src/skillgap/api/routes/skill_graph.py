"""The derived skill graph (Wikidata links and broader-skill edges), for administrators."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from skillgap.api.auth import require_admin
from skillgap.api.dependencies import DatabaseSession
from skillgap.taxonomy.wikidata_store import skill_graph

router = APIRouter(
    prefix="/skill-graph", tags=["skill graph"], dependencies=[Depends(require_admin)]
)


@router.get("/{taxonomy_version:path}")
async def graph(taxonomy_version: str, session: DatabaseSession) -> dict[str, Any]:
    try:
        return await skill_graph(session, taxonomy_version)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
    except SQLAlchemyError as error:
        raise HTTPException(503, "The skill graph is unavailable; check PostgreSQL") from error
