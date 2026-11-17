"""Choose a recall-oriented cutoff using grouped, cross-fitted LLM-label agreement."""

import argparse
import hashlib
import json
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from typing import Any

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import digest_json, normalized_description
from skillgap.market.eligibility_training import _write, read_labels, read_sample, score_records

VERSION = "broad-tech-policy/v1"


def load_model(model_dir: Path) -> tuple[Any, dict[str, Any]]:
    import joblib  # type: ignore[import-untyped]

    manifest = json.loads((model_dir / "manifest.json").read_text())
    if sha256_file(model_dir / "model.joblib") != manifest["model_sha256"]:
        raise ValueError("Model checksum mismatch")
    return joblib.load(model_dir / "model.joblib"), manifest


def at_cutoff(rows: list[dict[str, Any]], cutoff: float) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    for row in rows:
        positive = row["score"] >= cutoff
        if row["label"] == "tech":
            tp += positive
            fn += not positive
        else:
            fp += positive
            tn += not positive
    return {
        "cutoff": cutoff,
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "accuracy": (tp + tn) / len(rows) if rows else 0.0,
        "retained": tp + fp,
        "retention": (tp + fp) / len(rows) if rows else 0.0,
    }


def choose_cutoff(
    rows: list[dict[str, Any]],
    *,
    target: float = 0.98,
    group_target: float = 0.95,
    min_group: int = 20,
) -> tuple[float, list[dict[str, Any]]]:
    if not rows or not 0 < target <= 1 or not 0 < group_target <= 1 or min_group < 1:
        raise ValueError("Invalid cutoff selection inputs")
    groups = {
        group: [r for r in rows if r["sampling_stratum"] == group and r["label"] == "tech"]
        for group in {r["sampling_stratum"] for r in rows}
    }
    curve = []
    for number in range(51):
        cutoff = number / 100
        result = at_cutoff(rows, cutoff)
        result["groups_meet_target"] = all(
            sum(r["score"] >= cutoff for r in group) / len(group) >= group_target
            for group in groups.values()
            if len(group) >= min_group
        )
        curve.append(result)
    eligible = [r for r in curve if r["recall"] >= target and r["groups_meet_target"]]
    return max(r["cutoff"] for r in eligible), curve


def analyse(
    model_dir: Path,
    sample: Path,
    labels_dir: Path,
    output_root: Path,
    *,
    folds: int = 5,
    target: float = 0.98,
    group_target: float = 0.95,
    min_group: int = 20,
) -> Path:
    import numpy as np
    from scipy.sparse import hstack  # type: ignore[import-untyped]
    from sklearn.base import clone  # type: ignore[import-untyped]
    from sklearn.model_selection import StratifiedGroupKFold  # type: ignore[import-untyped]

    bundle, manifest = load_model(model_dir)
    labels = read_labels(sample, labels_dir)
    if digest_json([labels[k] for k in sorted(labels)]) != manifest["labels_sha256"]:
        raise ValueError("Analyse the exact labels used to train this model")
    rows = read_sample(sample)
    if len(labels) != len(rows):
        raise ValueError("Finish importing the training sample before choosing its cutoff")
    selected = [r for r in rows if labels[r["posting_key"]]["label"] != "uncertain"]
    y = np.array([int(labels[r["posting_key"]]["label"] == "tech") for r in selected])
    groups = [
        hashlib.sha256(normalized_description(r["description_text"]).encode()).hexdigest()
        for r in selected
    ]
    identity = {
        "version": VERSION,
        "code_sha256": sha256_file(Path(__file__)),
        "model_sha256": manifest["model_sha256"],
        "sample_sha256": manifest["sample_sha256"],
        "labels_sha256": manifest["labels_sha256"],
        "folds": folds,
        "seed": 20261029,
        "target_llm_tech_recall": target,
        "target_group_recall": group_target,
        "minimum_group_tech_examples": min_group,
    }
    output = output_root / digest_json(identity)[:24]
    if (output / "policy.json").exists():
        return output
    scores = np.zeros(len(selected))
    fold_ids = np.zeros(len(selected), dtype=int)
    splitter = StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=20261029)
    for fold, (train, held) in enumerate(splitter.split(np.zeros(len(y)), y, groups), 1):
        if len(set(y[train])) != 2:
            raise ValueError("A grouped fold has only one training class")
        parts = {name: clone(part) for name, part in bundle["parts"].items()}
        train_matrix = hstack(
            [
                part.fit_transform(
                    [
                        selected[i]["description_text" if name == "description" else "title"]
                        for i in train
                    ]
                )
                for name, part in parts.items()
            ],
            format="csr",
        )
        classifier = clone(bundle["classifier"]).fit(train_matrix, y[train])
        fold_bundle = {"parts": parts, "classifier": classifier, "manifest": bundle["manifest"]}
        scores[held] = score_records(fold_bundle, [selected[i] for i in held])
        fold_ids[held] = fold
        print(f"Cutoff analysis fold {fold}/{folds}: {len(held)} out-of-fold scores", flush=True)
    evidence = [
        {
            "posting_key": row["posting_key"],
            "label": labels[row["posting_key"]]["label"],
            "sampling_stratum": row.get("sampling_stratum", "unspecified"),
            "score": float(scores[i]),
            "fold": int(fold_ids[i]),
            "description_group": groups[i],
        }
        for i, row in enumerate(selected)
    ]
    cutoff, curve = choose_cutoff(
        evidence, target=target, group_target=group_target, min_group=min_group
    )
    output.mkdir(parents=True, exist_ok=True)
    score_path = output / "oof_scores.jsonl"
    score_path.write_text("".join(json.dumps(row) + "\n" for row in evidence))
    report = {
        "identity": identity,
        "cutoff": cutoff,
        "selected_metrics": at_cutoff(evidence, cutoff),
        "default_metrics": at_cutoff(evidence, 0.5),
        "threshold_curve": curve,
        "label_counts": dict(Counter(row["label"] for row in labels.values())),
        "unique_description_groups": len(set(groups)),
        "group_metrics": {
            group: at_cutoff([r for r in evidence if r["sampling_stratum"] == group], cutoff)
            for group in sorted({r["sampling_stratum"] for r in evidence})
        },
        "metrics_basis": f"Grouped {folds}-fold cross-fitted agreement with LLM labels; "
        "cutoff selected on these same scores, not independent final performance. "
        "The sample is role-enriched; retention is not archive prevalence. "
        "Scores are not calibrated confidence probabilities.",
    }
    _write(output / "report.json", report)
    policy = {
        **identity,
        "cutoff": cutoff,
        "score_rule": "retain score >= cutoff",
        "unscorable_rule": "separate unresolved queue; never treat as nontech",
        "oof_scores_sha256": sha256_file(score_path),
        "report_sha256": sha256_file(output / "report.json"),
        "package_versions": {
            name: version(name) for name in ("scikit-learn", "numpy", "scipy", "joblib")
        },
        "uncertain_input_sha256": sorted(
            r["input_sha256"] for r in rows if labels[r["posting_key"]]["label"] == "uncertain"
        ),
    }
    _write(output / "policy.json", {**policy, "policy_id": digest_json(policy)})
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--labels-dir", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    print(analyse(args.model_dir, args.sample, args.labels_dir, args.output_root))


if __name__ == "__main__":
    main()
