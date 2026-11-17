"""Does the CV model help? Dictionary-only against dictionary plus model on labelled CVs.

A label folder holds the CV files (PDF, Word or text) and `labels.jsonl`, one line per CV:

    {"file": "cv-01.pdf", "skills": ["skill:python", "skill:sql"], "untracked": ["Dagster"]}

`skills` are the vocabulary skill IDs a person says the CV shows; `untracked` are names of real
skills or tools in the CV that the vocabulary does not hold. Label before running, and choose the
model threshold on development CVs only: the same rule as the posting test sample.

Scores are skill level and micro-averaged over CVs, with 95% Wilson intervals:

- detection precision and recall, for the dictionary alone and with the model;
- for the "not tracked yet" list, the share of listed names that are labelled untracked
  (precision) and the share of labelled untracked names that were listed (recall).
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.extraction.cv import detect_skills, prepare_cv_text
from skillgap.extraction.model_spans import group_key
from skillgap.market.cloud_eval import _wilson
from skillgap.market.corpus import digest_json
from skillgap.preprocessing.documents import document_text

CV_EVAL_VERSION = "cv-eval/v1"


def load_labels(folder: Path) -> list[dict[str, Any]]:
    rows = []
    for number, line in enumerate((folder / "labels.jsonl").read_text("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not (folder / row["file"]).is_file():
            raise ValueError(f"labels.jsonl line {number}: {row['file']} is missing")
        rows.append({"file": row["file"], "skills": sorted(set(row.get("skills", []))),
                     "untracked": sorted({group_key(name) for name in row.get("untracked", [])})})
    if not rows:
        raise ValueError("labels.jsonl has no CVs")
    return rows


def _scores(tp: int, fp: int, fn: int) -> dict[str, Any]:
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision and recall else None)
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 4) if precision is not None else None,
        "precision_wilson_95": _wilson(tp, tp + fp),
        "recall": round(recall, 4) if recall is not None else None,
        "recall_wilson_95": _wilson(tp, tp + fn),
        "f1": round(f1, 4) if f1 is not None else None,
    }


def evaluate(
    cvs: list[tuple[dict[str, Any], str]],
    vocabulary: TechnologyVocabulary,
    model_spans: Any,
    *,
    coordination: bool,
) -> dict[str, Any]:
    """`cvs` holds (label row, extracted text); `model_spans(prepared_text)` returns spans."""
    totals = {"dictionary": [0, 0, 0], "with_model": [0, 0, 0], "untracked": [0, 0, 0]}
    per_cv = []
    for label, raw in cvs:
        gold = set(label["skills"])
        alone = detect_skills(raw, vocabulary, [], coordination=coordination)
        spans = model_spans(prepare_cv_text(raw))
        both = detect_skills(raw, vocabulary, [], coordination=coordination, model_spans=spans)
        row: dict[str, Any] = {"file": label["file"]}
        for name, result in (("dictionary", alone), ("with_model", both)):
            found = {item["skill_id"] for item in result["detections"]}
            counts = [len(found & gold), len(found - gold), len(gold - found)]
            totals[name] = [a + b for a, b in zip(totals[name], counts, strict=True)]
            row[name] = {"false_matches": sorted(found - gold), "missed": sorted(gold - found)}
        listed = {group_key(item["name"]) for item in both["untracked"]}
        wanted = set(label["untracked"])
        counts = [len(listed & wanted), len(listed - wanted), len(wanted - listed)]
        totals["untracked"] = [a + b for a, b in zip(totals["untracked"], counts, strict=True)]
        row["untracked"] = {"listed_not_labelled": sorted(listed - wanted),
                            "labelled_not_listed": sorted(wanted - listed)}
        per_cv.append(row)
    return {
        "cvs": len(cvs),
        "dictionary": _scores(*totals["dictionary"]),
        "with_model": _scores(*totals["with_model"]),
        "untracked_names": _scores(*totals["untracked"]),
        "per_cv": per_cv,
    }


async def _vocabulary(batch_id: str) -> tuple[TechnologyVocabulary, bool]:
    from skillgap.database.models import MarketBatch
    from skillgap.database.session import SessionFactory
    from skillgap.market.vocabulary_store import batch_vocabulary

    async with SessionFactory() as session:
        vocabulary = await batch_vocabulary(session, batch_id)
        batch = await session.get(MarketBatch, batch_id)
        return vocabulary, bool(batch is not None and batch.config.get("coordination_version"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--labels", type=Path, required=True, help="Folder with labels.jsonl")
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--model-path", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    try:
        from skillgap.services.cv_model import CvModel

        labels = load_labels(args.labels)
        cvs = [(row, document_text((args.labels / row["file"]).read_bytes(), max_pages=20))
               for row in labels]
        vocabulary, coordination = asyncio.run(_vocabulary(args.batch_id))
        model = CvModel(args.model_path, args.threshold)
        model._load()
        if model.state != "ready":
            raise ValueError(f"The CV model did not load from {args.model_path}")

        def spans(text: str) -> list[dict[str, Any]]:
            return [{"start": int(r["start"]), "end": int(r["end"]),
                     "score": round(float(r["score"]), 3)} for r in model._predict(text)]

        result = {
            "version": CV_EVAL_VERSION, "batch_id": args.batch_id,
            "taxonomy_version": vocabulary.version, "model_version": model.version,
            "threshold": args.threshold, "coordination": coordination,
            "labels_sha256": digest_json(labels),
            **evaluate(cvs, vocabulary, spans, coordination=coordination),
        }
    except (OSError, ValueError, KeyError) as error:
        print(f"CV evaluation failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error
    output = args.output_root / f"{result['labels_sha256'][:16]}-{args.threshold}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    summary = {key: result[key] for key in ("cvs", "dictionary", "with_model", "untracked_names")}
    print(json.dumps({"report_file": str(output), **summary}, indent=2))


if __name__ == "__main__":
    main()
