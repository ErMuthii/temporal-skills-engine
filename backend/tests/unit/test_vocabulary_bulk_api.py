"""Bulk vocabulary decisions require an exact preview and commit one audited batch."""

import pytest
from fastapi import HTTPException

from skillgap.api.routes import vocabulary


class FakeSession:
    def __init__(self):
        self.rows = []
        self.commits = 0

    def add(self, row):
        self.rows.append(row)

    async def commit(self):
        self.commits += 1


async def test_bulk_preview_and_exact_confirmation(monkeypatch) -> None:
    ranked = [
        {"candidate_id": "onet31:synthetic", "example": "Prometheus", "unique_postings": 120},
    ]
    proposal = {
        "onet31:synthetic": {
            "version": "onet-candidate-triage/v3-name-only",
            "decision": "approve_new", "label": "technical_skill", "confidence": "high",
            "reason": "Monitoring platform", "plan_id": "synthetic-plan",
        }
    }
    monkeypatch.setattr(vocabulary, "_discovery", lambda: ("discovery", {}, ranked))
    monkeypatch.setattr(vocabulary, "_suggestions", lambda *_: proposal)

    async def no_decisions(*_):
        return {}

    monkeypatch.setattr(vocabulary, "_latest_decisions", no_decisions)
    session = FakeSession()
    preview = await vocabulary.bulk_preview("admin", session, min_postings=100, limit=200)
    assert preview["total"] == preview["approve_new"] == 1
    with pytest.raises(HTTPException) as stale:
        await vocabulary.bulk_decisions(vocabulary.BulkDecisionInput(
            preview_id="0" * 64, min_postings=100, limit=200, confirm=True
        ), "admin", session)
    assert stale.value.status_code == 409
    assert session.rows == []

    saved = await vocabulary.bulk_decisions(vocabulary.BulkDecisionInput(
        preview_id=preview["preview_id"], min_postings=100, limit=200, confirm=True
    ), "admin", session)
    assert saved["saved"] == 1
    assert session.commits == 1
    assert session.rows[0].reviewer_user_id == "admin"
    assert "without job-context verification" in session.rows[0].note
