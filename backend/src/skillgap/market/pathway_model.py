"""A pathway classifier that runs on every request, with an explanation built from its weights.

The model is the logistic regression evaluated in ADR 0002: trained on the skill indicators of
the co-occurrence training split (four fifths of postings by key) and scored once on the held-out
fifth. Training needs scikit-learn and runs offline; the coefficients and held-out metrics are
stored per batch, so serving is plain arithmetic with no model file or ML library.

A score is the model's softmax output for a pathway. It says which pathway's postings the
student's skills most resemble according to the model, not which career fits them. Each skill's
contribution to a pathway is its coefficient minus that skill's mean coefficient over all
pathways (softmax is unchanged by a shift common to all pathways, so only the difference means
anything).
"""

import importlib
import math
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import MarketPathwayModel, MarketPostingSkillSet
from skillgap.market.cooccurrence import is_test_posting

MODEL_VERSION = "pathway-classifier/v1"
SEED = 20261023
REGULARISATION_C = 1.0
CALIBRATION_BINS = 10
SUPPORTING_SHOWN = 3
OPPOSING_SHOWN = 2

Posting = tuple[str, str, list[str]]


def expected_calibration_error(top_scores: list[float], correct: list[bool],
                               bins: int = CALIBRATION_BINS) -> float:
    """How far the top score is from the observed accuracy, averaged over equal-width bins."""
    total = len(top_scores)
    if not total:
        return 0.0
    error = 0.0
    for index in range(bins):
        low, high = index / bins, (index + 1) / bins
        members = [i for i, score in enumerate(top_scores)
                   if low < score <= high or (index == 0 and score == 0)]
        if members:
            confidence = sum(top_scores[i] for i in members) / len(members)
            accuracy = sum(correct[i] for i in members) / len(members)
            error += len(members) / total * abs(confidence - accuracy)
    return error


def train(postings: list[Posting], *, seed: int = SEED) -> dict[str, Any]:
    """Fit on the training split, score once on the held-out split, return storable weights."""
    metrics = importlib.import_module("sklearn.metrics")
    linear = importlib.import_module("sklearn.linear_model")
    feature_extraction = importlib.import_module("sklearn.feature_extraction")
    sklearn = importlib.import_module("sklearn")
    rows = [(key, family, sorted(set(skills))) for key, family, skills in postings if skills]
    train_rows = [row for row in rows if not is_test_posting(row[0])]
    test_rows = [row for row in rows if is_test_posting(row[0])]
    if not train_rows or not test_rows:
        raise ValueError("Need postings with skills on both sides of the held-out split")

    vectoriser = feature_extraction.DictVectorizer(sort=True)
    features = vectoriser.fit_transform([dict.fromkeys(skills, 1) for _, _, skills in train_rows])
    model = linear.LogisticRegression(max_iter=2000, C=REGULARISATION_C, random_state=seed)
    model.fit(features, [family for _, family, _ in train_rows])
    families = [str(label) for label in model.classes_]
    test_features = vectoriser.transform([dict.fromkeys(skills, 1) for _, _, skills in test_rows])
    truth = [family for _, family, _ in test_rows]
    probabilities = model.predict_proba(test_features)
    predicted = [families[int(row.argmax())] for row in probabilities]
    top_scores = [float(row.max()) for row in probabilities]
    held_out = {
        "macro_f1": round(float(metrics.f1_score(truth, predicted, average="macro")), 4),
        "accuracy": round(float(metrics.accuracy_score(truth, predicted)), 4),
        "per_family_f1": dict(zip(families, (
            round(float(value), 4) for value in
            metrics.f1_score(truth, predicted, average=None, labels=families)), strict=True)),
        "confusion": {
            "labels": families,
            "matrix": metrics.confusion_matrix(truth, predicted, labels=families).tolist(),
        },
        "expected_calibration_error": round(expected_calibration_error(
            top_scores, [p == t for p, t in zip(predicted, truth, strict=True)]), 4),
        "majority_share": round(max(Counter(truth).values()) / len(truth), 4),
    }
    coefficients = [[float(value) for value in row] for row in model.coef_]
    intercepts = [float(value) for value in model.intercept_]
    if len(families) == 2 and len(coefficients) == 1:
        # Two classes are stored as one row for the second; a ± half split gives the same softmax.
        coefficients = [[-value / 2 for value in coefficients[0]],
                        [value / 2 for value in coefficients[0]]]
        intercepts = [-intercepts[0] / 2, intercepts[0] / 2]
    return {
        "families": families,
        "features": [str(name) for name in vectoriser.get_feature_names_out()],
        "coefficients": [[round(value, 6) for value in row] for row in coefficients],
        "intercepts": [round(value, 6) for value in intercepts],
        "train_postings": len(train_rows),
        "test_postings": len(test_rows),
        "metrics": held_out,
        "params": {"C": REGULARISATION_C, "seed": seed, "solver": model.solver,
                   "max_iter": 2000, "split": "co-occurrence key split (1 in 5 held out)",
                   "scikit_learn": sklearn.__version__},
    }


def predict(model: dict[str, Any], known_ids: list[str],
            names: dict[str, str] | None = None) -> dict[str, Any]:
    """Scores for every pathway and the skills behind each, in plain arithmetic."""
    names = names or {}
    index = {skill: position for position, skill in enumerate(model["features"])}
    known = sorted(set(known_ids))
    active = [index[skill] for skill in known if skill in index]
    coefficients: list[list[float]] = model["coefficients"]
    logits = [intercept + sum(row[i] for i in active)
              for row, intercept in zip(coefficients, model["intercepts"], strict=True)]
    peak = max(logits)
    exps = [math.exp(value - peak) for value in logits]
    total = sum(exps)
    families = model["families"]
    pathways = []
    for k, family in enumerate(families):
        weights = []
        for skill in known:
            if skill not in index:
                continue
            column = [row[index[skill]] for row in coefficients]
            weights.append((skill, column[k] - sum(column) / len(column)))
        supporting = sorted((item for item in weights if item[1] > 0), key=lambda item: -item[1])
        opposing = sorted((item for item in weights if item[1] < 0), key=lambda item: item[1])
        pathways.append({
            "family": family,
            "score_pct": round(100 * exps[k] / total, 1),
            "supporting": [{"skill_id": skill, "name": names.get(skill, skill),
                            "weight": round(weight, 3)}
                           for skill, weight in supporting[:SUPPORTING_SHOWN]],
            "opposing": [{"skill_id": skill, "name": names.get(skill, skill),
                          "weight": round(weight, 3)}
                         for skill, weight in opposing[:OPPOSING_SHOWN]],
        })
    pathways.sort(key=lambda item: (-item["score_pct"], item["family"]))
    return {
        "pathways": pathways,
        "skills_used": len(active),
        "skills_unknown_to_model": len(known) - len(active),
    }


async def build_pathway_model(session: AsyncSession, batch_id: str, *,
                              rebuild: bool = False) -> dict[str, Any]:
    """Train once per batch from the stored skill sets; rows and metrics in one transaction."""
    from skillgap.market.explanations import ROLE_LABELS
    from skillgap.market.skill_sets import ensure_skill_sets

    existing = await session.get(MarketPathwayModel, (batch_id, MODEL_VERSION))
    if existing is not None and not rebuild:
        return {"batch_id": batch_id, "model_version": MODEL_VERSION, "built": False,
                **existing.metrics}
    await ensure_skill_sets(session, batch_id)
    rows = (await session.execute(
        select(MarketPostingSkillSet.posting_key, MarketPostingSkillSet.role_family,
               MarketPostingSkillSet.skill_ids)
        .where(MarketPostingSkillSet.batch_id == batch_id,
               MarketPostingSkillSet.role_family.in_(tuple(ROLE_LABELS)))
    )).all()
    fitted = train([(key, family, list(skills)) for key, family, skills in rows])
    if existing is not None:
        await session.delete(existing)
        await session.flush()
    session.add(MarketPathwayModel(
        batch_id=batch_id, model_version=MODEL_VERSION, families=fitted["families"],
        features=fitted["features"], coefficients=fitted["coefficients"],
        intercepts=fitted["intercepts"], train_postings=fitted["train_postings"],
        test_postings=fitted["test_postings"], metrics=fitted["metrics"],
        params=fitted["params"], trained_at=datetime.now(UTC),
    ))
    await session.commit()
    return {"batch_id": batch_id, "model_version": MODEL_VERSION, "built": True,
            "train_postings": fitted["train_postings"], "test_postings": fitted["test_postings"],
            **fitted["metrics"]}


_LOADED: dict[tuple[str, str, datetime], dict[str, Any]] = {}


async def load_pathway_model(session: AsyncSession, batch_id: str) -> dict[str, Any] | None:
    """The stored model for a batch. The weights are read once per training run and process; a
    cheap check of the training time picks up a rebuilt model without a restart."""
    trained_at = await session.scalar(
        select(MarketPathwayModel.trained_at).where(
            MarketPathwayModel.batch_id == batch_id,
            MarketPathwayModel.model_version == MODEL_VERSION))
    if trained_at is None:
        return None
    key = (batch_id, MODEL_VERSION, trained_at)
    if key not in _LOADED:
        row = await session.get(MarketPathwayModel, (batch_id, MODEL_VERSION))
        if row is None:
            return None
        _LOADED[key] = {
            "model_version": row.model_version, "families": row.families,
            "features": row.features, "coefficients": row.coefficients,
            "intercepts": row.intercepts, "train_postings": row.train_postings,
            "test_postings": row.test_postings, "metrics": row.metrics,
            "trained_at": row.trained_at.isoformat(),
        }
    return _LOADED[key]


def classify(model: dict[str, Any] | None, known_ids: list[str], names: dict[str, str],
             labels: dict[str, str]) -> dict[str, Any]:
    """The response block for the interface and the PDF."""
    if model is None:
        return {"state": "not_built"}
    summary = {
        "model_version": model["model_version"],
        "train_postings": model["train_postings"],
        "test_postings": model["test_postings"],
        "macro_f1": model["metrics"]["macro_f1"],
        "accuracy": model["metrics"]["accuracy"],
        "expected_calibration_error": model["metrics"]["expected_calibration_error"],
    }
    if not known_ids:
        return {"state": "no_skills", **summary}
    result = predict(model, known_ids, names)
    if not result["skills_used"]:
        return {"state": "no_known_features", **summary}
    for item in result["pathways"]:
        item["label"] = labels.get(item["family"], item["family"])
    return {
        "state": "ready", **summary, **result,
        "method": (
            f"A logistic regression trained on the skills named in {model['train_postings']:,} "
            f"postings predicts which pathway's postings your skills resemble. On "
            f"{model['test_postings']:,} postings it never saw, it named the right pathway "
            f"{round(100 * model['metrics']['accuracy'])}% of the time (macro-F1 "
            f"{model['metrics']['macro_f1']:.2f}). Scores add up to 100 across the six pathways; "
            "they describe postings, not which career fits you, and pathway labels come from job "
            "titles."
        ),
    }
