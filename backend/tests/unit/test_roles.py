"""Specific roles come from title rules first, then JobBERT within the posting's family."""

from collections import Counter

import pytest

from skillgap.market.nearest import rank_targets, role_skill_coverage, similarity
from skillgap.market.roles import (
    JOBBERT_FAMILIES,
    ROLES,
    assign_roles,
    normalise_title,
    role_version,
    rule_role,
)


@pytest.mark.parametrize(("title", "words", "seniority"), [
    ("Senior Software Engineer II", "software engineer", "senior"),
    ("Sr. Data Engineer", "data engineer", "senior"),
    ("Android Developer - AI Finance Agent", "android developer", "unspecified"),
    ("Internship – Data Engineer - Pipelines", "data engineer", "intern"),
    ("Software Engineer I, QA (New Grad)", "software engineer qa", "entry"),
    ("Associate Senior Information Security Analyst", "information security analyst", "senior"),
    ("Vice President, Full-Stack Engineer", "full stack engineer", "senior"),
])
def test_titles_lose_seniority_grades_and_suffixes(title, words, seniority):
    assert normalise_title(title) == (words, seniority)


def test_rules_stay_inside_the_family_and_prefer_specific_roles():
    assert rule_role("full stack software engineer", "software_engineering") == (
        "full_stack_engineer")
    assert rule_role("java developer", "software_engineering") == "software_engineer"
    assert rule_role("application security engineer", "cybersecurity") == (
        "application_security_engineer")
    assert rule_role("data platform engineer", "infrastructure") == "platform_engineer"
    # "data engineer" is a data role, but not inside infrastructure.
    assert rule_role("data engineer", "infrastructure") is None
    assert rule_role("quality assurance technician", "quality_assurance") is None


def test_role_ids_are_unique_and_every_family_has_roles():
    assert len({role.role_id for role in ROLES}) == len(ROLES)
    families = {role.family for role in ROLES}
    assert families == JOBBERT_FAMILIES | {"quality_assurance"}


class FakeEncoder:
    """Titles containing a prototype's distinctive word land next to that prototype."""

    WORDS = ("scien", "ios", "nurse", "security")

    def __call__(self, texts: list[str]) -> list[list[float]]:
        return [[1.0 if word in text.lower() else 0.0 for word in self.WORDS] + [0.1]
                for text in texts]


def test_jobbert_places_leftovers_within_their_family_or_abstains():
    titles = [
        ("Head of Data Science", "data_ai"),          # no rule; nearest is Data Scientist
        ("Registered Nurse Coordinator", "data_ai"),  # nearest is a non-software title
        ("iOS Wizard", "data_ai"),                    # nearest role is in another family
        ("QA Assistenz GMP", "quality_assurance"),    # QA is placed by rules only
        ("Data Engineer", "data_ai"),                 # a rule decides first
    ]
    result = assign_roles(titles, FakeEncoder())
    assert result[("Data Engineer", "data_ai")]["method"] == "rule"
    head = result[("Head of Data Science", "data_ai")]
    assert (head["method"], head["role_id"]) == ("jobbert", "data_scientist")
    assert head["seniority"] == "senior"
    for key in titles[1:4]:
        assert result[key]["role_id"] is None and result[key]["method"] == "family"
    assert result[("QA Assistenz GMP", "quality_assurance")]["score"] is None


def test_rules_only_assignment_needs_no_model():
    result = assign_roles([("Some Unusual Title", "data_ai")], None)
    assert result[("Some Unusual Title", "data_ai")] == {
        "role_id": None, "seniority": "unspecified", "method": "family", "score": None}


def test_the_version_changes_with_the_model():
    assert role_version("a") != role_version("b")
    assert role_version("a").startswith("title-roles/v1-")


def test_similarity_is_cosine_between_marked_skills_and_shares():
    assert similarity({"python"}, {"python": 1.0}) == 1.0
    assert similarity(set(), {"python": 1.0}) == 0.0
    assert similarity({"python", "sql"}, {"python": 0.6, "sql": 0.8}) == pytest.approx(
        1.4 / (2 ** 0.5))


def test_targets_are_ranked_with_the_shared_skills_behind_them():
    profiles = [
        {"kind": "pathway", "family": "data_ai", "target_role": None, "label": "data and AI",
         "postings": 100, "shares": {"python": 0.7, "sql": 0.6}},
        {"kind": "role", "family": "mobile_development", "target_role": "android_developer",
         "label": "Android developer", "postings": 100, "shares": {"kotlin": 0.8, "git": 0.3}},
    ]
    ranked = rank_targets(["python", "git"], profiles, {"python": "Python", "git": "Git"})
    assert [item["label"] for item in ranked] == ["data and AI", "Android developer"]
    assert ranked[0]["shared_skills"] == ["Python"] and "shares" not in ranked[0]


def test_role_coverage_uses_common_skills_and_distinguishes_zero_from_no_group():
    counts = Counter({"python": 34, "sql": 24, "git": 16, "other": 15, "rare": 14})
    groups = role_skill_coverage({"python", "rare"}, counts, 100, {
        "python": "Languages", "sql": "Databases", "git": "Delivery and testing",
        "rare": "Cloud and systems",
    })
    assert {item["group"]: (item["marked"], item["total"]) for item in groups} == {
        "programming": (1, 1), "data": (0, 1), "delivery": (0, 1), "other": (0, 1),
    }


def test_role_coverage_caps_the_skill_set_and_breaks_count_ties_by_id():
    counts = Counter({f"skill:{index:02}": 40 for index in reversed(range(32))})
    assert role_skill_coverage({"skill:29", "skill:30"}, counts, 200, {}) == [
        {"group": "other", "marked": 1, "total": 30},
    ]
