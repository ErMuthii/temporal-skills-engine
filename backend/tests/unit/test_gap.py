"""Pooled profiles and the gap report are built from the monthly report's own counts."""

from collections import Counter
from typing import Any

import pytest

from skillgap.api.routes import market
from skillgap.market.gap import assemble_gap, latest_change
from skillgap.market.profiles import pooled_profile
from skillgap.market.statistics import assemble_statistics

PERIODS = ["2026-08", "2026-09"]
SKILLS = {
    "skill:python": ("Python", "language", {"2026-08": 60, "2026-09": 70}),
    "skill:sql": ("SQL", "language", {"2026-08": 40, "2026-09": 40}),
    "skill:docker": ("Docker", "tool", {"2026-08": 30, "2026-09": 34}),
    "skill:ccna": ("CCNA", "certification", {"2026-08": 20, "2026-09": 16}),
    "skill:cobol": ("COBOL", "language", {"2026-08": 10, "2026-09": 5}),  # 15 < 30 postings
}


def _trend(
    processed_last: int | None = None,
    totals: int = 100,
    skills: dict[str, tuple[str, str, dict[str, int]]] = SKILLS,
) -> dict[str, Any]:
    last = totals if processed_last is None else processed_last
    stats = assemble_statistics(
        PERIODS, Counter({period: totals for period in PERIODS}),
        Counter({"2026-08": totals, "2026-09": last}),
        {sid: Counter(by) for sid, (_, _, by) in skills.items()},
        Counter({(sid, period): n for sid, (_, _, by) in skills.items()
                 for period, n in by.items()}), 0,
        {sid: name for sid, (name, _, _) in skills.items()},
        Counter({period: min(90, totals) for period in PERIODS}),
        kinds={sid: kind for sid, (_, kind, _) in skills.items()},
    )
    return {"filters": {"role": "data_ai", "country": None}, **stats}


def test_pooled_shares_sum_months_over_the_whole_window():
    profile = pooled_profile(_trend())
    assert profile["state"] == "complete"
    assert profile["window"] == {"periods": PERIODS, "start": "2026-08", "end": "2026-09"}
    assert profile["total_postings"] == 200
    python = profile["skills"][0]
    assert (python["name"], python["postings"], python["share_pct"]) == ("Python", 130, 65.0)
    assert profile["without_tracked_skills_pct"] == 10.0


def test_pooled_figures_are_withheld_for_partial_or_small_windows():
    partial = pooled_profile(_trend(processed_last=60))
    assert partial["state"] == "partial" and partial["incomplete_periods"] == ["2026-09"]
    assert all(item["share_pct"] is None for item in partial["skills"])
    small = pooled_profile(_trend(totals=10))
    assert small["state"] == "insufficient_sample"
    assert assemble_gap(_trend(totals=10), ["skill:python"], "all")["coverage"] is None


def test_coverage_counts_known_skills_among_the_most_named():
    gap = assemble_gap(_trend(), ["skill:python", "skill:ccna", "skill:rust"], "all", top_n=3)
    assert [item["name"] for item in gap["top_skills"]] == ["Python", "SQL", "Docker"]
    assert gap["coverage"]["covered"] == 1 and gap["coverage"]["top_n"] == 3
    assert gap["coverage"]["pct"] == 33.33
    # Weighted by pooled share: 65 / (65 + 40 + 32).
    assert gap["coverage"]["share_weighted_pct"] == 47.45
    assert [item["name"] for item in gap["gaps"]] == ["SQL", "Docker"]
    # Known skills outside the top list keep their share; unseen ones say so.
    assert [(item["name"], item["share_pct"]) for item in gap["other_known"]] == [
        ("CCNA", 18.0), ("skill:rust", None)]


def test_related_coverage_is_reported_beside_direct_coverage():
    known = ["skill:docker"]
    plain = assemble_gap(_trend(), known, "all", top_n=3)
    related = assemble_gap(_trend(), known, "all", top_n=3,
                           narrower_of={"skill:sql": ["skill:docker", "skill:rust"]})
    assert related["coverage"]["covered"] == plain["coverage"]["covered"] == 1
    assert related["coverage"]["share_weighted_pct"] == plain["coverage"]["share_weighted_pct"]
    sql = next(row for row in related["gaps"] if row["skill_id"] == "skill:sql")
    assert sql["via_related"] == [{"skill_id": "skill:docker", "name": "Docker"}]
    assert related["coverage"]["via_related"] == 1 and plain["coverage"]["via_related"] == 0
    assert related["coverage"]["with_related_pct"] == round(100 * 2 / 3, 2)
    assert all(row["via_related"] == [] for row in plain["gaps"])


def test_skills_with_too_few_postings_and_other_kinds_are_left_out():
    everything = assemble_gap(_trend(), [], "all")
    assert "COBOL" not in [item["name"] for item in everything["top_skills"]]
    tools = assemble_gap(_trend(), ["skill:docker"], "tool")
    assert [item["name"] for item in tools["top_skills"]] == ["Docker"]
    assert tools["coverage"]["pct"] == 100.0


def test_narrow_complete_cohort_keeps_supported_skills_and_saved_matches():
    skills = {
        "skill:python": ("Python", "language", {"2026-08": 12, "2026-09": 11}),
        "skill:sql": ("SQL", "language", {"2026-08": 9, "2026-09": 9}),
        "skill:git": ("Git", "tool", {"2026-08": 4, "2026-09": 4}),
        "skill:rare": ("Rare", "tool", {"2026-08": 2, "2026-09": 3}),
    }
    gap = assemble_gap(_trend(totals=22, skills=skills), ["skill:python"], "all")
    assert gap["profile"]["total_postings"] == 44
    assert gap["coverage"]["minimum_skill_postings"] == 7
    assert gap["coverage"]["covered"] == 1
    assert [item["name"] for item in gap["top_skills"]] == ["Python", "SQL", "Git"]


def test_the_latest_valid_monthly_change_is_kept_as_context():
    python = next(skill for skill in _trend()["skills"] if skill["skill_id"] == "skill:python")
    assert latest_change(python) == {"period": "2026-09", "points": 10.0}
    partial = next(skill for skill in _trend(processed_last=60)["skills"]
                   if skill["skill_id"] == "skill:python")
    assert latest_change(partial) is None


@pytest.fixture
def gap_client(client, monkeypatch):
    from test_cv_skills import FakeSession

    from skillgap.api.main import app
    from skillgap.database.session import get_session

    calls: list[dict[str, Any]] = []

    async def fake_build(_session: Any, batch_id: str, **kwargs: Any) -> dict[str, Any]:
        if batch_id == "missing":
            raise ValueError("Extraction batch not found")
        calls.append(kwargs)
        return {"gap_id": "g", **kwargs}

    async def fake_session() -> Any:
        yield FakeSession({})

    monkeypatch.setattr(market, "build_gap", fake_build)
    app.dependency_overrides[get_session] = fake_session
    try:
        yield client, calls
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_the_gap_endpoint_needs_a_target_pathway(gap_client):
    client, calls = gap_client
    assert client.get("/api/v1/market/batches/b1/gap").status_code == 422
    assert client.get("/api/v1/market/batches/b1/gap?role=astronaut").status_code == 422
    response = client.get("/api/v1/market/batches/b1/gap?role=data_ai&country=Kenya&kind=tool")
    assert response.status_code == 200
    assert calls[-1] == {"role": "data_ai", "country": "Kenya", "kind": "tool", "known_ids": [],
                         "target_role": None}
    client.get("/api/v1/market/batches/b1/gap?role=data_ai&target_role=data_engineer")
    assert calls[-1]["target_role"] == "data_engineer"
    assert client.get("/api/v1/market/batches/missing/gap?role=data_ai").status_code == 404
