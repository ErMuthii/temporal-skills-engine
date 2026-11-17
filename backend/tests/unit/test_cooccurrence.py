"""Learn-alongside suggestions come from pair counts, with lift and support guards."""

from skillgap.market.cooccurrence import (
    alongside_scores,
    evaluate_alongside,
    is_test_posting,
    learn_alongside,
    pair_key,
)

# 1,000 synthetic postings: Docker is named in 200, Kubernetes in 150 (120 of them with
# Docker), Python in 600 (110 with Docker, so below its 60% base rate), Helm in 20.
POSTINGS = {"docker": 200, "kubernetes": 150, "python": 600, "helm": 20, "git": 300}
PAIRS = {
    pair_key("docker", "kubernetes"): 120,
    pair_key("docker", "python"): 110,
    pair_key("docker", "helm"): 18,
    pair_key("docker", "git"): 90,
    pair_key("git", "python"): 250,
}
SKILLS = {key: {"name": key.title(), "kind": "tool"} for key in POSTINGS}


def test_pairs_are_stored_in_one_order():
    assert pair_key("b", "a") == pair_key("a", "b") == ("a", "b")


def test_suggestions_need_lift_above_one_and_enough_support():
    scores = alongside_scores(["docker"], PAIRS, POSTINGS, 1000)
    assert scores["kubernetes"] == (0.6, "docker")
    # 55% of Docker postings name Python, below Python's 60% overall share: no lift.
    assert scores["python"] == (0.0, None)
    # Helm has too few postings to be suggested at all.
    assert "helm" not in scores
    # The known skill is never suggested back.
    assert "docker" not in scores


def test_the_strongest_known_skill_explains_each_suggestion():
    rows = learn_alongside(["docker", "git"], PAIRS, POSTINGS, 1000, SKILLS)
    assert [row["name"] for row in rows] == ["Python", "Kubernetes"]
    python, kubernetes = rows
    assert (kubernetes["with_skill"], kubernetes["both_postings"], kubernetes["with_postings"]) == (
        "Docker", 120, 200)
    assert kubernetes["conditional_pct"] == 60.0 and kubernetes["lift"] == 4.0
    # Python is lifted by Git (250 of 300 = 83%), not by Docker.
    assert python["with_skill"] == "Git" and python["conditional_pct"] == 83.33


def test_mean_averages_over_every_known_skill():
    scores = alongside_scores(["docker", "git"], PAIRS, POSTINGS, 1000, method="mean")
    assert scores["kubernetes"] == (0.3, None)  # (0.6 + 0.0) / 2, above its 15% share


def test_no_known_skills_with_support_means_no_suggestions():
    assert alongside_scores(["helm"], PAIRS, POSTINGS, 1000) == {}
    assert learn_alongside([], PAIRS, POSTINGS, 1000, SKILLS) == []


def test_evaluation_counts_pairs_on_training_postings_only():
    def key(index: int) -> str:
        return f"{index:08x}" + "0" * 56

    # Every fifth key is a test posting. Training teaches that A goes with B, and that
    # C and D are the most popular skills overall.
    sets = {}
    for index in range(400):
        skills = ["a", "b"] if index % 3 == 0 else ["c", "d"]
        if is_test_posting(key(index)):
            skills = ["a", "b", "x"]
        sets[key(index)] = skills
    result = evaluate_alongside(sets, k=1)
    assert result["test_cases"] == 80
    # Hiding A or B: co-occurrence recovers it, popularity guesses C. Hiding X: neither.
    assert result["hit_rate"]["popularity"] == 0
    assert 0.5 < result["hit_rate"]["max"] < 0.8
