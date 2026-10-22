"""The skills report is assembled only from the trend report and checked explanations."""

from collections import Counter
from typing import Any

import pytest

from skillgap.market.report import assemble_report, choose_period
from skillgap.market.statistics import assemble_statistics

PERIODS = ["2026-08", "2026-09"]


def _trend(processed_last: int = 100) -> dict[str, Any]:
    skills = {"skill:python": {"2026-08": 40, "2026-09": 50},
              "skill:docker": {"2026-08": 30, "2026-09": 35},
              "skill:ccna": {"2026-08": 5, "2026-09": 8},
              "skill:cobol": {"2026-08": 1}}
    stats = assemble_statistics(
        PERIODS, Counter({p: 100 for p in PERIODS}),
        Counter({"2026-08": 100, "2026-09": processed_last}),
        {sid: Counter(by) for sid, by in skills.items()},
        Counter({(sid, p): n for sid, by in skills.items() for p, n in by.items()}), 0,
        {"skill:python": "Python", "skill:docker": "Docker", "skill:ccna": "CCNA",
         "skill:cobol": "COBOL"},
        Counter({p: 50 for p in PERIODS}),
        kinds={"skill:python": "language", "skill:docker": "tool",
               "skill:ccna": "certification", "skill:cobol": "language"},
    )
    return {"filters": {"role": None, "country": None}, **stats}


def test_the_latest_complete_month_is_used_unless_another_is_chosen() -> None:
    assert choose_period(_trend(), None) == "2026-09"
    assert choose_period(_trend(processed_last=60), None) == "2026-08"
    with pytest.raises(ValueError, match="complete"):
        choose_period(_trend(processed_last=60), "2026-09")


def test_next_skills_skip_known_ones_and_carry_their_explanation() -> None:
    explanation = {"sentences": [{"text": "Checked.", "facts": []}]}
    body = assemble_report(
        _trend(), "2026-09", "all", ["skill:python", "skill:cobol"],
        {"skill:docker": explanation}, {"skill:docker": [{"posting_key": "p"}]},
    )
    assert [item["name"] for item in body["top_skills"]] == ["Python", "Docker", "CCNA"]
    assert [item["name"] for item in body["next_skills"]] == ["Docker"]
    assert body["next_skills"][0]["explanation"] == explanation
    # A marked skill absent this month stays listed, without a share.
    assert [(item["name"], item["share_pct"]) for item in body["known_skills"]] == [
        ("Python", 50.0), ("COBOL", None)]
    assert {group["kind"] for group in body["kind_highlights"]} == {
        "language", "tool", "certification"}
    assert body["summary"]["known_observed"] == 1


def test_one_kind_narrows_lists_but_not_shares() -> None:
    body = assemble_report(_trend(), "2026-09", "certification", [], {}, {})
    assert [(item["name"], item["share_pct"]) for item in body["top_skills"]] == [("CCNA", 8.0)]
    assert body["kind_highlights"] == []
    assert body["summary"]["skills_observed"] == 1
