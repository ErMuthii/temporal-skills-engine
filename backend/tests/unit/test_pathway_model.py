import hashlib

import pytest

from skillgap.market.pathway_model import (
    classify,
    expected_calibration_error,
    predict,
    train,
)

DATA = ["skill:python", "skill:sql", "skill:pandas"]
INFRA = ["skill:kubernetes", "skill:terraform", "skill:linux"]


def key(number: int) -> str:
    return hashlib.sha256(str(number).encode()).hexdigest()


def synthetic_postings() -> list[tuple[str, str, list[str]]]:
    """Two pathways told apart by their skills; Git appears in both."""
    rows = []
    for number in range(400):
        family, skills = ("data_ai", DATA) if number % 2 else ("infrastructure", INFRA)
        rows.append((key(number), family, [*skills[: 1 + number % 3], "skill:git"]))
    rows.append((key(9999), "data_ai", []))  # no skill: left out of training and testing
    return rows


@pytest.fixture(scope="module")
def model() -> dict:
    fitted = train(synthetic_postings())
    return {"model_version": "test", **fitted}


def test_training_reports_held_out_metrics(model: dict) -> None:
    assert model["families"] == ["data_ai", "infrastructure"]
    assert model["train_postings"] + model["test_postings"] == 400
    assert model["metrics"]["macro_f1"] == 1.0
    assert 0 <= model["metrics"]["expected_calibration_error"] <= 1
    assert len(model["coefficients"]) == 2
    assert len(model["coefficients"][0]) == len(model["features"]) == 7


def test_prediction_names_the_skills_behind_each_pathway(model: dict) -> None:
    result = predict(model, ["skill:python", "skill:git", "skill:unknown"],
                     {"skill:python": "Python"})
    top, other = result["pathways"]
    assert top["family"] == "data_ai" and top["score_pct"] > 50
    assert round(top["score_pct"] + other["score_pct"], 1) == 100.0
    assert [item["name"] for item in top["supporting"]] == ["Python"]
    assert [item["skill_id"] for item in other["opposing"]] == ["skill:python"]
    # Git appears in both pathways, so it pushes towards neither much; unknown skills are counted.
    assert result["skills_used"] == 2 and result["skills_unknown_to_model"] == 1


def test_scores_are_repeatable_and_order_free(model: dict) -> None:
    first = predict(model, ["skill:terraform", "skill:linux"])
    again = predict(model, ["skill:linux", "skill:terraform", "skill:linux"])
    assert first == again
    assert first["pathways"][0]["family"] == "infrastructure"


def test_states_for_missing_model_and_skills(model: dict) -> None:
    labels = {"data_ai": "data and AI", "infrastructure": "infrastructure"}
    assert classify(None, ["skill:python"], {}, labels) == {"state": "not_built"}
    assert classify(model, [], {}, labels)["state"] == "no_skills"
    assert classify(model, ["skill:unknown"], {}, labels)["state"] == "no_known_features"
    ready = classify(model, ["skill:sql"], {}, labels)
    assert ready["state"] == "ready" and ready["pathways"][0]["label"] == "data and AI"
    assert "not which career fits you" in ready["method"]


def test_calibration_error_is_zero_when_scores_match_accuracy() -> None:
    assert expected_calibration_error([1.0, 1.0], [True, True]) == 0
    assert expected_calibration_error([0.9, 0.9], [False, False]) == pytest.approx(0.9)
