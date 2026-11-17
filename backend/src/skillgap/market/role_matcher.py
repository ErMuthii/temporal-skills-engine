"""Auditable JobBERT title retrieval; never infer observed skills from a title."""

import hashlib
import json
import math
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

MODEL_ID = "TechWolf/JobBERT-v2"
MODEL_REVISION = "99bb455558be0040a64d5ba9beddaa9d646a75ca"
MATCHER_VERSION = "jobbert-title-pilot/v1"


@dataclass(frozen=True)
class Prototype:
    title: str
    family: str | None


# Occupational examples informed by the prior exploratory audit. The saved sample is
# therefore development data for this pilot, not a clean held-out test set. Freeze a
# fresh, independently reviewed sample before claiming generalisation performance.
# None denotes a plausible non-software neighbour.
PROTOTYPES = (
    Prototype("Software Engineer", "software_engineering"),
    Prototype("Backend Software Developer", "software_engineering"),
    Prototype("Frontend Web Developer", "software_engineering"),
    Prototype("Full Stack Software Engineer", "software_engineering"),
    Prototype("Application Software Developer", "software_engineering"),
    Prototype("Embedded Software Engineer", "software_engineering"),
    Prototype("Data Scientist", "data_ai"),
    Prototype("Machine Learning Engineer", "data_ai"),
    Prototype("Data Engineer", "data_ai"),
    Prototype("Business Intelligence Developer", "data_ai"),
    Prototype("Analytics Engineer", "data_ai"),
    Prototype("DevOps Engineer", "infrastructure"),
    Prototype("Site Reliability Engineer", "infrastructure"),
    Prototype("Cloud Platform Engineer", "infrastructure"),
    Prototype("Systems Administrator", "infrastructure"),
    Prototype("Network Engineer", "infrastructure"),
    Prototype("Cybersecurity Analyst", "cybersecurity"),
    Prototype("Application Security Engineer", "cybersecurity"),
    Prototype("Security Operations Engineer", "cybersecurity"),
    Prototype("Penetration Tester", "cybersecurity"),
    Prototype("Software Quality Assurance Engineer", "quality_assurance"),
    Prototype("Software Test Automation Engineer", "quality_assurance"),
    Prototype("SDET Software Development Engineer in Test", "quality_assurance"),
    Prototype("Android Developer", "mobile_development"),
    Prototype("iOS Software Engineer", "mobile_development"),
    Prototype("Mobile Application Developer", "mobile_development"),
    Prototype("Food Safety Quality Assurance Technician", None),
    Prototype("Manufacturing Quality Assurance Manager", None),
    Prototype("Laboratory Quality Control Analyst", None),
    Prototype("Customer Service Quality Assurance Analyst", None),
    Prototype("Clinical Data Management Specialist", None),
    Prototype("Healthcare Performance Analyst", None),
    Prototype("Materials Application Engineer", None),
    Prototype("Electrical Power Systems Engineer", None),
    Prototype("Mechanical Design Engineer", None),
    Prototype("Data Center Facilities Operations Manager", None),
    Prototype("Sales Account Manager", None),
    Prototype("Marketing Director", None),
    Prototype("Registered Nurse", None),
    Prototype("Retail Store Supervisor", None),
)


class TitleEncoder(Protocol):
    def encode(self, titles: list[str]) -> list[list[float]]: ...


class JobBertEncoder:
    """Load the pinned model lazily so API/tests do not require ML dependencies."""

    def __init__(self, model_id: str = MODEL_ID, revision: str = MODEL_REVISION):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as error:
            raise RuntimeError("Install the optional role-model dependency first") from error
        self.model = SentenceTransformer(model_id, revision=revision, trust_remote_code=False)

    def encode(self, titles: list[str]) -> list[list[float]]:
        import torch
        from sentence_transformers.util import batch_to_device

        result: list[list[float]] = []
        for start in range(0, len(titles), 32):
            features = self.model.tokenize(titles[start : start + 32])
            features = batch_to_device(features, self.model.device)
            # JobBERT has an asymmetric projection; titles use its anchor branch.
            features["text_keys"] = ["anchor"]
            with torch.inference_mode():
                vectors = self.model.forward(features)["sentence_embedding"]
            result.extend(vectors.cpu().tolist())
        return result


def _normalise(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if not math.isfinite(norm) or norm == 0 or any(not math.isfinite(x) for x in vector):
        raise ValueError("Encoder returned an invalid embedding")
    return [value / norm for value in vector]


def rank_title(
    title: str, title_vector: list[float], prototype_vectors: list[list[float]],
    *, baseline_family: str | None = None, ambiguity_margin: float = 0.03,
) -> dict[str, Any]:
    if not math.isfinite(ambiguity_margin) or ambiguity_margin < 0:
        raise ValueError("Ambiguity margin must be finite and non-negative")
    if len(prototype_vectors) != len(PROTOTYPES):
        raise ValueError("Prototype vector count does not match the fixed bank")
    vector = _normalise(title_vector)
    scores = [sum(a * b for a, b in zip(vector, _normalise(candidate), strict=True))
              for candidate in prototype_vectors]
    positives = sorted(
        ((score, index) for index, score in enumerate(scores) if PROTOTYPES[index].family),
        reverse=True,
    )
    negatives = sorted(
        ((score, index) for index, score in enumerate(scores) if PROTOTYPES[index].family is None),
        reverse=True,
    )
    positive_score, positive_index = positives[0]
    negative_score, negative_index = negatives[0]
    margin = positive_score - negative_score
    decision = (
        "review" if abs(margin) <= ambiguity_margin
        else "accept" if margin > 0 else "reject"
    )
    return {
        "title": title,
        "baseline_family": baseline_family,
        "suggested_family": PROTOTYPES[positive_index].family,
        "decision": decision,
        "margin": round(margin, 6),
        "best_positive": {"title": PROTOTYPES[positive_index].title,
                          "score": round(positive_score, 6)},
        "best_negative": {"title": PROTOTYPES[negative_index].title,
                          "score": round(negative_score, 6)},
        "top_positive": [
            {"title": PROTOTYPES[index].title, "family": PROTOTYPES[index].family,
             "score": round(score, 6)} for score, index in positives[:3]
        ],
    }


def score_sample(
    sample_dir: Path, encoder: TitleEncoder, *, ambiguity_margin: float = 0.03,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    manifest = json.loads((sample_dir / "manifest.json").read_text())
    if manifest.get("version") != "openjob-title-eligibility-review/v1":
        raise ValueError("Unsupported eligibility sample version")
    if manifest.get("source_complete") is not True:
        raise ValueError("Role pilot requires a sample from a complete source inventory")
    sample_path = sample_dir / "sample.jsonl"
    if hashlib.sha256(sample_path.read_bytes()).hexdigest() != manifest["sample_sha256"]:
        raise ValueError("Eligibility sample checksum mismatch")
    with sample_path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    if len(rows) != manifest["sample_count"] or len({r["posting_key"] for r in rows}) != len(rows):
        raise ValueError("Eligibility sample count or keys do not match its manifest")
    titles = [prototype.title for prototype in PROTOTYPES] + [row["title"] for row in rows]
    vectors = encoder.encode(titles)
    if len(vectors) != len(titles):
        raise ValueError("Encoder did not return one embedding per title")
    bank = vectors[: len(PROTOTYPES)]
    predictions = []
    for row, vector in zip(rows, vectors[len(PROTOTYPES):], strict=True):
        predictions.append({
            "posting_key": row["posting_key"],
            "stratum": row["stratum"],
            "source_row_sha256": row["source_row_sha256"],
            **rank_title(
                row["title"], vector, bank,
                baseline_family=row.get("predicted_role_family"),
                ambiguity_margin=ambiguity_margin,
            ),
        })
    summary = {
        "version": MATCHER_VERSION,
        "sample_id": manifest["sample_id"],
        "sample_sha256": manifest["sample_sha256"],
        "sample_count": len(predictions),
        "prototype_sha256": hashlib.sha256(json.dumps(
            [asdict(p) for p in PROTOTYPES], sort_keys=True
        ).encode()).hexdigest(),
        "ambiguity_margin": ambiguity_margin,
        "decisions": dict(Counter(row["decision"] for row in predictions)),
        "by_stratum": {
            stratum: dict(Counter(row["decision"] for row in predictions
                                  if row["stratum"] == stratum))
            for stratum in ("accepted", "rejected_tech_hint", "rejected_random")
        },
        "warning": (
            "Development-sample diagnostic only: prototypes were informed by a prior "
            "exploratory audit. Independent labels and a fresh holdout are needed "
            "before using this model for automatic corpus eligibility."
        ),
    }
    return predictions, summary


def score_frozen_corpus_preview(
    corpus_dir: Path, encoder: TitleEncoder, *, limit: int = 256,
    ambiguity_margin: float = 0.03,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Smoke-test accepted corpus records without replacing their eligibility."""
    if not 1 <= limit <= 1024:
        raise ValueError("Corpus preview must contain 1 to 1024 postings")
    manifest = json.loads((corpus_dir / "manifest.json").read_text())
    if manifest.get("source_complete") is not True:
        raise ValueError("Corpus preview requires a complete source inventory")
    postings_path = corpus_dir / "postings.jsonl"
    digest = hashlib.sha256()
    with postings_path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != manifest.get("postings_sha256"):
        raise ValueError("Frozen corpus postings checksum mismatch")
    rows = []
    with postings_path.open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                rows.append(json.loads(line))
            if len(rows) == limit:
                break
    if len(rows) != limit or len({row["posting_key"] for row in rows}) != limit:
        raise ValueError("Corpus preview has missing or duplicate posting identities")
    unique_titles = list(dict.fromkeys(row["title"] for row in rows))
    all_titles = [prototype.title for prototype in PROTOTYPES] + unique_titles
    vectors = encoder.encode(all_titles)
    if len(vectors) != len(all_titles):
        raise ValueError("Encoder did not return one embedding per title")
    bank = vectors[: len(PROTOTYPES)]
    by_title = dict(zip(unique_titles, vectors[len(PROTOTYPES):], strict=True))
    predictions = [
        {
            "posting_key": row["posting_key"],
            "source_row_sha256": row["row_sha256"],
            "text_sha256": row["text_sha256"],
            **rank_title(
                row["title"], by_title[row["title"]], bank,
                baseline_family=row["role_family"], ambiguity_margin=ambiguity_margin,
            ),
        }
        for row in rows
    ]
    report = {
        "version": MATCHER_VERSION,
        "corpus_id": manifest["corpus_id"],
        "postings_sha256": manifest["postings_sha256"],
        "preview_count": limit,
        "unique_title_count": len(unique_titles),
        "decisions": dict(Counter(row["decision"] for row in predictions)),
        "warning": (
            "Accepted-corpus preview only. This cannot measure recall among excluded "
            "source rows and must not replace frozen eligibility or market counts."
        ),
    }
    return predictions, report


def evaluate_review(
    sample_dir: Path, prediction_file: Path, review_file: Path,
) -> dict[str, Any]:
    """Compare fixed predictions with independently reviewed labels by stratum."""
    manifest = json.loads((sample_dir / "manifest.json").read_text())
    sample_path = sample_dir / "sample.jsonl"
    if hashlib.sha256(sample_path.read_bytes()).hexdigest() != manifest["sample_sha256"]:
        raise ValueError("Eligibility sample checksum mismatch")
    with sample_path.open(encoding="utf-8") as handle:
        sample_rows = [json.loads(line) for line in handle if line.strip()]
    with prediction_file.open(encoding="utf-8") as handle:
        prediction_rows = [json.loads(line) for line in handle if line.strip()]
    with review_file.open(encoding="utf-8") as handle:
        review_rows = [json.loads(line) for line in handle if line.strip()]
    sample = {row["posting_key"]: row for row in sample_rows}
    predictions = {row["posting_key"]: row for row in prediction_rows}
    reviews = {row["posting_key"]: row for row in review_rows}
    if (len(predictions) != manifest["sample_count"] or len(reviews) != len(predictions)
            or len(sample_rows) != len(sample) or len(prediction_rows) != len(predictions)
            or len(review_rows) != len(reviews)
            or set(reviews) != set(predictions) or set(predictions) != set(sample)):
        raise ValueError("Predictions and reviewed labels must cover the complete sample")
    for key, prediction in predictions.items():
        source = sample[key]
        if (prediction["stratum"] != source["stratum"]
                or prediction["source_row_sha256"] != source["source_row_sha256"]
                or prediction["title"] != source["title"]):
            raise ValueError("Prediction does not match its frozen source row")
    by_stratum: dict[str, dict[str, int]] = {}
    for stratum in ("accepted", "rejected_tech_hint", "rejected_random"):
        counts: Counter[str] = Counter()
        for key, prediction in predictions.items():
            if prediction["stratum"] != stratum:
                continue
            label = reviews[key].get("technical_role")
            if not isinstance(label, bool):
                raise ValueError("Every eligibility label must be independently reviewed")
            baseline_accept = stratum == "accepted"
            decision = prediction["decision"]
            if decision not in {"accept", "reject", "review"}:
                raise ValueError("Unknown model decision")
            counts["reviewed"] += 1
            counts["technical"] += int(label)
            counts["baseline_errors"] += int(baseline_accept != label)
            counts["model_errors"] += int(decision != "review" and (decision == "accept") != label)
            counts["model_reviews"] += int(decision == "review")
        by_stratum[stratum] = dict(counts)
    return {
        "version": MATCHER_VERSION,
        "sample_id": manifest["sample_id"],
        "by_stratum": by_stratum,
        "limitation": (
            "Development-sample diagnostic: prototypes were informed by prior exploratory "
            "audit. Do not pool strata into population-wide precision or recall, or claim "
            "independent performance. Freeze a fresh holdout before corpus auto-acceptance."
        ),
    }
