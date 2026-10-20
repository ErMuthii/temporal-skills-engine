"""A learned role-eligibility classifier: trained on silver labels, scored on human gold.

The title rules admit some non-software roles (food-safety or manufacturing "quality assurance",
coating "application development") and miss some digital-tooling roles. This module asks whether a
small model that also reads the description can do better, without touching the frozen corpus.

Honesty rules built in: the human-reviewed eligibility sample scores the model and never trains
it; every training posting is checked against the evaluation samples by key and text hash; all
variants are reported side by side; and corpus-wide output is a list of postings to *review*, not
corrections. The 48-row sample is development data, so a fresh reserved sample is still needed
before claiming final accuracy.
"""

import argparse
import hashlib
import importlib
import json
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.cloud_eval import _wilson
from skillgap.market.corpus import iter_corpus_records, verified_corpus_manifest
from skillgap.market.eligibility_negatives import EASY_NEGATIVE_TITLES
from skillgap.market.silver_labels import ExcludedPostings, load_excluded

VERSION = "eligibility-model/v1"
DESCRIPTION_CHARS = 1500
MIN_PER_CLASS = 8
RANDOM_STATE = 20261021


class TitleEncoder(Protocol):
    def encode(self, titles: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class Example:
    key: str
    title: str
    description: str
    label: bool


@dataclass(frozen=True)
class GoldExample(Example):
    rule_says_technical: bool
    stratum: str


@dataclass(frozen=True)
class ModelConfig:
    """Which signals a variant uses; all use class-balanced logistic regression."""

    title_words: bool = True
    title_chars: bool = True
    description: bool = False
    embeddings: bool = False
    regularisation: float = 1.0


VARIANTS: dict[str, ModelConfig] = {
    "title_tfidf": ModelConfig(),
    "title_description_tfidf": ModelConfig(description=True),
    "jobbert_title": ModelConfig(title_words=False, title_chars=False, embeddings=True),
    "tfidf_plus_jobbert": ModelConfig(description=True, embeddings=True),
}
EMBEDDING_VARIANTS = {name for name, config in VARIANTS.items() if config.embeddings}


def _sklearn() -> Any:
    """scikit-learn modules, loaded lazily so the API and CI type-check need no ML stack."""
    return {
        "text": importlib.import_module("sklearn.feature_extraction.text"),
        "linear": importlib.import_module("sklearn.linear_model"),
        "metrics": importlib.import_module("sklearn.metrics"),
        "model_selection": importlib.import_module("sklearn.model_selection"),
        "sparse": importlib.import_module("scipy.sparse"),
        "joblib": importlib.import_module("joblib"),
        "numpy": importlib.import_module("numpy"),
    }


# ---- data -------------------------------------------------------------------------------


def _truthy(value: object) -> bool:
    return value is True or str(value).strip().lower() == "true"


def load_gold(directory: Path) -> list[GoldExample]:
    """Blind human eligibility reviews joined to their text; incomplete or altered sets fail."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    sample_path = directory / "sample.jsonl"
    if sha256_file(sample_path) != manifest["sample_sha256"]:
        raise ValueError("The eligibility sample changed since it was frozen")
    with sample_path.open(encoding="utf-8") as handle:
        sample = {row["posting_key"]: row for row in map(json.loads, filter(str.strip, handle))}
    with (directory / "reviews.jsonl").open(encoding="utf-8") as handle:
        reviews = {row["posting_key"]: row for row in map(json.loads, filter(str.strip, handle))}
    if set(reviews) != set(sample):
        raise ValueError(f"Only {len(reviews)} of {len(sample)} eligibility rows are reviewed")
    return [
        GoldExample(
            key=key, title=row["title"], description=row["description_text"],
            label=_truthy(reviews[key]["technical_role"]),
            rule_says_technical=str(row.get("predicted_role_family")) not in ("None", "", "null"),
            stratum=str(row.get("stratum", "unknown")),
        )
        for key, row in sample.items()
    ]


def exclusions_for(
    corpus_id: str, sample_dirs: list[Path], gold: list[GoldExample]
) -> ExcludedPostings:
    """Every evaluation posting, by key and by text, including the eligibility gold itself."""
    base = load_excluded(sample_dirs, corpus_id)
    return ExcludedPostings(
        keys=base.keys | {item.key for item in gold},
        text_hashes=base.text_hashes
        | {hashlib.sha256(item.description.encode()).hexdigest() for item in gold},
        sample_ids=base.sample_ids,
    )


def load_training_examples(
    silver_dirs: list[Path], corpus: Path, excluded: ExcludedPostings
) -> tuple[list[Example], Counter[str]]:
    """Clear technical / non-technical silver labels, minus anything used for evaluation."""
    if not silver_dirs:
        raise ValueError("Pass at least one silver-label run directory")
    manifest = verified_corpus_manifest(corpus)
    labels: dict[str, dict[str, Any]] = {}
    for directory in silver_dirs:
        path = directory / "labels.jsonl"
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                for line in filter(str.strip, handle):
                    row = json.loads(line)
                    labels[row["posting_key"]] = row
    skipped: Counter[str] = Counter()
    wanted: dict[str, bool] = {}
    for key, row in labels.items():
        if row["technical_role"] is None:
            skipped["borderline_not_used"] += 1
        elif key in excluded.keys:
            skipped["evaluation_overlap_dropped"] += 1
        else:
            wanted[key] = bool(row["technical_role"])
    examples: list[Example] = []
    for posting in iter_corpus_records(corpus, manifest):
        if posting.posting_key not in wanted:
            continue
        if labels[posting.posting_key]["text_sha256"] != posting.text_sha256:
            raise ValueError("A silver label does not match the frozen corpus text")
        if posting.text_sha256 in excluded.text_hashes:
            skipped["evaluation_overlap_dropped"] += 1
            continue
        examples.append(Example(
            posting.posting_key, posting.title, posting.description_text,
            wanted[posting.posting_key],
        ))
    return examples, skipped


def easy_negative_examples() -> list[Example]:
    """Hand-written generic non-digital titles (no description); see eligibility_negatives."""
    return [
        Example(f"synthetic-easy-negative-{index}", title, "", False)
        for index, title in enumerate(EASY_NEGATIVE_TITLES)
    ]


# ---- model ------------------------------------------------------------------------------


class EligibilityModel:
    def __init__(self, config: ModelConfig, encoder: TitleEncoder | None = None) -> None:
        if config.embeddings and encoder is None:
            raise ValueError("This variant needs a title encoder")
        self.config = config
        self.encoder = encoder
        self.parts: dict[str, Any] = {}
        self.classifier: Any = None

    def _matrix(self, examples: Sequence[Example], *, fit: bool) -> Any:
        sk = _sklearn()
        blocks = []
        titles = [item.title for item in examples]
        descriptions = [item.description[:DESCRIPTION_CHARS] for item in examples]
        vectorizers = {
            "title_words": lambda: sk["text"].TfidfVectorizer(
                ngram_range=(1, 2), sublinear_tf=True),
            "title_chars": lambda: sk["text"].TfidfVectorizer(
                analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True),
            "description": lambda: sk["text"].TfidfVectorizer(
                ngram_range=(1, 2), sublinear_tf=True, stop_words="english",
                max_features=20000),
        }
        for name, texts in (("title_words", titles), ("title_chars", titles),
                            ("description", descriptions)):
            if not getattr(self.config, name):
                continue
            if fit:
                self.parts[name] = vectorizers[name]()
                blocks.append(self.parts[name].fit_transform(texts))
            else:
                blocks.append(self.parts[name].transform(texts))
        if self.config.embeddings:
            assert self.encoder is not None
            dense = sk["numpy"].asarray(self.encoder.encode(titles), dtype="float64")
            norms = sk["numpy"].linalg.norm(dense, axis=1, keepdims=True)
            blocks.append(sk["sparse"].csr_matrix(dense / sk["numpy"].maximum(norms, 1e-12)))
        return sk["sparse"].hstack(blocks).tocsr()

    def fit(self, examples: list[Example]) -> "EligibilityModel":
        labels = [item.label for item in examples]
        positives, negatives = sum(labels), len(labels) - sum(labels)
        if min(positives, negatives) < MIN_PER_CLASS:
            raise ValueError(
                f"Need at least {MIN_PER_CLASS} technical and {MIN_PER_CLASS} non-technical "
                f"examples; have {positives} and {negatives}. Label more postings first."
            )
        sk = _sklearn()
        matrix = self._matrix(examples, fit=True)
        self.classifier = sk["linear"].LogisticRegression(
            C=self.config.regularisation, class_weight="balanced", solver="liblinear",
            random_state=RANDOM_STATE,
        ).fit(matrix, labels)
        return self

    def predict_proba(self, examples: Sequence[Example]) -> list[float]:
        if self.classifier is None:
            raise ValueError("Fit the model first")
        matrix = self._matrix(examples, fit=False)
        return [float(value) for value in self.classifier.predict_proba(matrix)[:, 1]]

    def save(self, path: Path, summary: dict[str, Any]) -> None:
        if self.config.embeddings:
            raise ValueError("Models with an encoder are re-created from the config, not pickled")
        _sklearn()["joblib"].dump(
            {"version": VERSION, "config": self.config.__dict__, "parts": self.parts,
             "classifier": self.classifier, "summary": summary}, path,
        )

    @classmethod
    def load(cls, path: Path) -> "EligibilityModel":
        data = _sklearn()["joblib"].load(path)
        if data.get("version") != VERSION:
            raise ValueError("This model file was made by a different version")
        model = cls(ModelConfig(**data["config"]))
        model.parts, model.classifier = data["parts"], data["classifier"]
        return model


# ---- evaluation -------------------------------------------------------------------------


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def classification_metrics(
    truth: list[bool], predicted: list[bool], scores: list[float] | None = None
) -> dict[str, Any]:
    tp = sum(t and p for t, p in zip(truth, predicted, strict=True))
    fp = sum((not t) and p for t, p in zip(truth, predicted, strict=True))
    fn = sum(t and (not p) for t, p in zip(truth, predicted, strict=True))
    tn = len(truth) - tp - fp - fn
    result: dict[str, Any] = {
        "n": len(truth), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": _ratio(tp, tp + fp), "recall": _ratio(tp, tp + fn),
        "f1": _ratio(2 * tp, 2 * tp + fp + fn), "accuracy": _ratio(tp + tn, len(truth)),
        "non_technical_recall": _ratio(tn, tn + fp),
        "precision_wilson_95": _wilson(tp, tp + fp), "recall_wilson_95": _wilson(tp, tp + fn),
        "auc": None,
    }
    if scores is not None and 0 < sum(truth) < len(truth):
        result["auc"] = round(float(_sklearn()["metrics"].roc_auc_score(truth, scores)), 4)
    return result


def evaluate_on_gold(
    model: EligibilityModel, gold: list[GoldExample], *, threshold: float = 0.5
) -> dict[str, Any]:
    scores = model.predict_proba(gold)
    predicted = [score >= threshold for score in scores]
    truth = [item.label for item in gold]
    by_stratum = {
        name: classification_metrics(
            [t for t, g in zip(truth, gold, strict=True) if g.stratum == name],
            [p for p, g in zip(predicted, gold, strict=True) if g.stratum == name],
        )
        for name in sorted({item.stratum for item in gold})
    }
    return {**classification_metrics(truth, predicted, scores), "by_stratum": by_stratum}


def rule_baseline(gold: list[GoldExample]) -> dict[str, Any]:
    truth = [item.label for item in gold]
    predicted = [item.rule_says_technical for item in gold]
    return {
        **classification_metrics(truth, predicted),
        "by_stratum": {
            name: classification_metrics(
                [t for t, g in zip(truth, gold, strict=True) if g.stratum == name],
                [p for p, g in zip(predicted, gold, strict=True) if g.stratum == name],
            )
            for name in sorted({item.stratum for item in gold})
        },
    }


def balanced_threshold(truth: list[bool], scores: list[float]) -> float:
    """Cut-off that best balances technical and non-technical recall; uses no gold labels."""
    candidates = sorted(set(scores))
    best, best_value = 0.5, -1.0
    for low, high in zip(candidates, candidates[1:], strict=False):
        cut = (low + high) / 2
        tp = sum(t and score >= cut for t, score in zip(truth, scores, strict=True))
        tn = sum((not t) and score < cut for t, score in zip(truth, scores, strict=True))
        value = tp / max(1, sum(truth)) + tn / max(1, len(truth) - sum(truth))
        if value > best_value:
            best, best_value = cut, value
    return round(best, 4)


def cross_validate(
    examples: list[Example], config: ModelConfig, encoder: TitleEncoder | None,
    *, folds: int = 5, extra_training: Sequence[Example] = (),
) -> dict[str, Any]:
    """Out-of-fold scores on the silver data: a stability check, not an accuracy claim."""
    sk = _sklearn()
    labels = [item.label for item in examples]
    folds = max(2, min(folds, sum(labels), len(labels) - sum(labels)))
    splitter = sk["model_selection"].StratifiedKFold(
        n_splits=folds, shuffle=True, random_state=RANDOM_STATE)
    scores = [0.0] * len(examples)
    for train_index, test_index in splitter.split([0] * len(examples), labels):
        fold = EligibilityModel(config, encoder).fit(
            [examples[i] for i in train_index] + list(extra_training))
        for index, score in zip(
            test_index, fold.predict_proba([examples[i] for i in test_index]), strict=True
        ):
            scores[index] = score
    threshold = balanced_threshold(labels, scores)
    result = classification_metrics(labels, [s >= threshold for s in scores], scores)
    return {"folds": folds, "threshold": threshold, **{k: result[k] for k in (
        "n", "precision", "recall", "non_technical_recall", "accuracy", "auc")}}


# ---- corpus audit -----------------------------------------------------------------------


def audit_corpus(
    model: EligibilityModel, corpus: Path, skip_keys: set[str], *,
    flag_below: float = 0.2, sample_size: int = 150, batch_size: int = 4000,
) -> dict[str, Any]:
    """Score the frozen corpus and list the postings the model questions, for human review."""
    manifest = verified_corpus_manifest(corpus)
    per_family: dict[str, Counter[str]] = {}
    flagged: list[tuple[float, dict[str, Any]]] = []
    batch: list[Example] = []
    families: list[str] = []
    stamp: list[str] = []

    def flush() -> None:
        if not batch:
            return
        for item, family, posted, score in zip(
            batch, families, stamp, model.predict_proba(batch), strict=True
        ):
            counts = per_family.setdefault(family, Counter())
            counts["scored"] += 1
            if score < flag_below:
                counts["questioned"] += 1
                flagged.append((score, {
                    "posting_key": item.key, "title": item.title, "rule_role_family": family,
                    "posted_month": posted, "technical_probability": round(score, 4),
                }))
        batch.clear()
        families.clear()
        stamp.clear()

    for posting in iter_corpus_records(corpus, manifest):
        if posting.posting_key in skip_keys:
            continue
        batch.append(Example(posting.posting_key, posting.title, posting.description_text, True))
        families.append(posting.role_family)
        stamp.append(posting.posted_at.strftime("%Y-%m"))
        if len(batch) >= batch_size:
            flush()
    flush()
    flagged.sort(key=lambda item: item[0])
    questioned_titles = Counter(item["title"] for _, item in flagged)
    rng = random.Random(RANDOM_STATE)
    middle = [item for _, item in flagged]
    return {
        "corpus_id": manifest["corpus_id"],
        "flag_below": flag_below,
        "scored": sum(c["scored"] for c in per_family.values()),
        "questioned": len(flagged),
        "by_rule_family": {
            family: {
                "scored": counts["scored"], "questioned": counts["questioned"],
                "questioned_pct": round(100 * counts["questioned"] / counts["scored"], 2),
            } for family, counts in sorted(per_family.items())
        },
        "most_questioned_titles": questioned_titles.most_common(25),
        "lowest_scoring": middle[:sample_size],
        "random_questioned": rng.sample(middle, min(sample_size, len(middle))),
        "meaning": (
            "Postings the model gives a low technical probability. These are candidates for "
            "human review, not corrections: the model learned from few non-technical examples "
            "and may be wrong. Nothing here changes the frozen corpus or any denominator."
        ),
    }


# ---- command line -----------------------------------------------------------------------


def _jobbert() -> TitleEncoder:
    from skillgap.market.role_matcher import JobBertEncoder

    return JobBertEncoder()


def run_experiment(
    silver_dirs: list[Path], corpus: Path, sample_dirs: list[Path], gold_dir: Path,
    output_dir: Path, *, variants: list[str], save_variant: str,
    encoder: TitleEncoder | None = None,
) -> dict[str, Any]:
    gold = load_gold(gold_dir)
    corpus_id = verified_corpus_manifest(corpus)["corpus_id"]
    excluded = exclusions_for(corpus_id, sample_dirs, gold)
    examples, skipped = load_training_examples(silver_dirs, corpus, excluded)
    positives = sum(item.label for item in examples)
    if min(positives, len(examples) - positives) < MIN_PER_CLASS:
        raise ValueError(
            f"Need at least {MIN_PER_CLASS} of each class to train; have {positives} technical "
            f"and {len(examples) - positives} non-technical. Label more postings first."
        )
    unknown = set(variants) - set(VARIANTS)
    base_save = save_variant.removesuffix("+easy_negatives")
    if unknown or base_save not in VARIANTS:
        raise ValueError("Unknown variant name")
    if encoder is None and any(name in EMBEDDING_VARIANTS for name in variants):
        encoder = _jobbert()
    output_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {"rule_baseline": rule_baseline(gold)}
    saved = None
    easy = easy_negative_examples()
    for name in variants:
        for augmented in (False, True):
            extra = easy if augmented else []
            label = f"{name}+easy_negatives" if augmented else name
            model = EligibilityModel(VARIANTS[name], encoder).fit(examples + extra)
            validation = cross_validate(
                examples, VARIANTS[name], encoder, extra_training=extra)
            results[label] = {
                # Default 0.5 cut-off, and the cut-off chosen from silver cross-validation only.
                "gold": evaluate_on_gold(model, gold),
                "gold_at_silver_threshold": evaluate_on_gold(
                    model, gold, threshold=validation["threshold"]),
                "silver_cross_validation": validation,
                "synthetic_easy_negatives": len(extra),
            }
            if label == save_variant and not VARIANTS[name].embeddings:
                saved = output_dir / f"model-{label}.joblib"
                model.save(saved, {"trained_on": len(examples), "easy_negatives": len(extra)})
    report = {
        "version": VERSION,
        "training": {
            "examples": len(examples), "technical": positives,
            "non_technical": len(examples) - positives, "skipped": dict(skipped),
            "excluded_evaluation_postings": len(excluded.keys),
            "excluded_sample_ids": sorted(excluded.sample_ids),
            "silver_runs": sorted(path.name for path in silver_dirs),
        },
        "gold": {"rows": len(gold), "technical": sum(item.label for item in gold),
                 "sample_dir": gold_dir.name},
        "results": results,
        "saved_model": str(saved) if saved else None,
        "limitations": [
            "Training labels are unverified silver output from a language model.",
            "Variants marked +easy_negatives also train on hand-written generic non-digital job "
            "titles with no description (see eligibility_negatives.py); compare them with the "
            "plain variants to see their effect.",
            "Silver postings all passed the title rules, so non-technical examples are only the "
            "rule's false admissions; the model cannot learn to recover roles the rule missed.",
            "The gold sample has 48 rows, so every interval is wide. It is development data: "
            "choosing a variant on it is mild tuning, and a fresh reserved sample is needed "
            "before any final accuracy claim.",
        ],
    }
    (output_dir / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    train = sub.add_parser("train")
    train.add_argument("--silver-run", action="append", required=True, type=Path)
    train.add_argument("--corpus", required=True, type=Path)
    train.add_argument("--exclude-sample-dir", action="append", default=[], type=Path)
    train.add_argument("--gold-dir", required=True, type=Path)
    train.add_argument("--output-dir", required=True, type=Path)
    train.add_argument("--variant", action="append")
    train.add_argument("--save-variant", default="title_description_tfidf+easy_negatives")
    audit = sub.add_parser("audit")
    audit.add_argument("--model", required=True, type=Path)
    audit.add_argument("--corpus", required=True, type=Path)
    audit.add_argument("--output", required=True, type=Path)
    audit.add_argument("--skip-silver-run", action="append", default=[], type=Path)
    audit.add_argument("--flag-below", type=float, default=0.2)
    args = parser.parse_args()
    if args.command == "train":
        report = run_experiment(
            args.silver_run, args.corpus, args.exclude_sample_dir, args.gold_dir,
            args.output_dir, variants=args.variant or list(VARIANTS),
            save_variant=args.save_variant,
        )
    else:
        skip: set[str] = set()
        for directory in args.skip_silver_run:
            path = directory / "labels.jsonl"
            if path.exists():
                with path.open(encoding="utf-8") as handle:
                    skip |= {json.loads(line)["posting_key"] for line in filter(str.strip, handle)}
        report = audit_corpus(
            EligibilityModel.load(args.model), args.corpus, skip, flag_below=args.flag_below)
        args.output.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2)[:6000])


if __name__ == "__main__":
    main()
