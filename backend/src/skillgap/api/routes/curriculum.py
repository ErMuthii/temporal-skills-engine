"""Curriculum gap reports: admin-only until the owner decides who else should see them."""

import json
import re
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from skillgap.api.auth import require_admin
from skillgap.core.config import settings

router = APIRouter(
    prefix="/curriculum", tags=["curriculum gap"], dependencies=[Depends(require_admin)]
)
GAP_ID = re.compile(r"^[0-9a-f]{64}$")


def _root() -> Path:
    return settings.annotation_data_root / "processed" / "curriculum_gap"


def _read(gap_id: str) -> dict[str, Any]:
    path = _root() / gap_id / "report.json"
    if not path.exists():
        raise HTTPException(404, "That curriculum analysis was not found")
    report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return report


@router.get("/gaps")
def list_reports(response: Response) -> dict[str, Any]:
    """Prepared analyses, newest first; empty when none has been generated."""
    response.headers["Cache-Control"] = "private, no-store"
    root = _root()
    items = []
    for path in sorted(root.glob("*/report.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        report = json.loads(path.read_text(encoding="utf-8"))
        items.append({
            "gap_id": report["gap_id"], "source_kind": report["source_kind"],
            "programme": report["programme"], "period": report["market"]["period"],
            "role": report["market"]["role"], "coverage": report["coverage"],
        })
    return {"items": items}


@router.get("/gap")
def get_report(
    response: Response,
    gap_id: Annotated[str | None, Query(pattern=GAP_ID.pattern)] = None,
) -> dict[str, Any]:
    """One analysis (the newest unless `gap_id` is given), with its validated summary."""
    response.headers["Cache-Control"] = "private, no-store"
    if gap_id is None:
        latest = _root() / "latest.json"
        if not latest.exists():
            raise HTTPException(
                404, "No curriculum analysis has been prepared yet. Run make curriculum-analyze."
            )
        gap_id = json.loads(latest.read_text(encoding="utf-8"))["gap_id"]
        if not isinstance(gap_id, str) or not GAP_ID.fullmatch(gap_id):
            raise HTTPException(404, "The latest-analysis pointer is not valid")
    return _read(gap_id)
