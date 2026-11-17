from datetime import date

from skillgap.market.statistics import build_statistics, months


def test_unique_postings_negative_examples_and_percentage_point_changes():
    postings = {"a": "2025-01", "b": "2025-01", "c": "2025-02", "d": "2025-02"}
    report = build_statistics(
        ["2025-01", "2025-02"],
        postings,
        set(postings),
        [("a", "python"), ("a", "python"), ("c", "python"), ("d", "python")],
        {"python": "Python"},
        minimum_sample=2,
    )
    values = report["skills"][0]["periods"]
    assert values[0]["postings_mentioning_skill"] == 1
    assert values[0]["mention_occurrences"] == 2
    assert values[0]["share_pct"] == 50
    assert values[1]["share_pct"] == 100
    assert values[1]["change_percentage_points"] == 50
    assert values[1]["relative_change_pct"] == 100
    assert report["periods"][0]["postings_without_tracked_skills"] == 1
    assert report["periods"][0]["without_tracked_skills_pct"] == 50
    assert report["periods"][1]["postings_without_tracked_skills"] == 0


def test_partial_extractions_do_not_treat_missing_results_as_negatives():
    report = build_statistics(
        ["2025-01"],
        {"a": "2025-01", "b": "2025-01"},
        {"a"},
        [("a", "python"), ("b", "python")],
        {},
        minimum_sample=1,
    )
    assert report["periods"][0]["state"] == "partial"
    assert report["periods"][0]["coverage_pct"] == 50
    assert report["periods"][0]["postings_without_tracked_skills"] == 0
    assert report["periods"][0]["without_tracked_skills_pct"] is None
    assert report["skills"][0]["periods"][0]["share_pct"] is None
    assert report["skills"][0]["periods"][0]["postings_mentioning_skill"] == 1


def test_empty_periods_zero_baselines_small_samples_and_unmapped_mentions():
    report = build_statistics(
        ["2025-01", "2025-02", "2025-03"],
        {"a": "2025-01", "b": "2025-03"},
        {"a", "b"},
        [("b", "python"), ("a", None)],
        {},
    )
    values = report["skills"][0]["periods"]
    assert values[0]["share_pct"] == 0
    assert values[1]["share_pct"] is None
    assert values[2]["change_percentage_points"] is None
    assert report["unmapped_mention_occurrences"] == 1
    assert report["periods"][0]["postings_without_tracked_skills"] == 1
    assert report["periods"][0]["without_tracked_skills_pct"] == 100
    assert report["periods"][1]["without_tracked_skills_pct"] is None
    report = build_statistics(
        ["2025-01", "2025-02"],
        {"a": "2025-01", "b": "2025-02"},
        {"a", "b"},
        [("b", "python")],
        {},
        minimum_sample=1,
    )
    assert report["skills"][0]["periods"][1]["relative_change_pct"] is None
    assert months(date(2025, 12, 1), date(2026, 2, 1)) == ["2025-12", "2026-01"]
