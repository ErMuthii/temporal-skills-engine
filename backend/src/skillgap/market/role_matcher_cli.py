"""Run an isolated JobBERT-v2 title-eligibility pilot on a frozen review sample."""

import argparse
import json
from pathlib import Path

from skillgap.market.role_matcher import (
    MODEL_ID,
    MODEL_REVISION,
    JobBertEncoder,
    evaluate_review,
    score_frozen_corpus_preview,
    score_sample,
)


def _write_once(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_text(encoding="utf-8") != content:
            raise ValueError(f"Refusing to overwrite a different pilot result: {path}")
        return
    path.write_text(content, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    score = subcommands.add_parser("score", help="Score the frozen sample without changing it")
    score.add_argument("--sample-dir", required=True, type=Path)
    score.add_argument("--output", required=True, type=Path)
    score.add_argument("--margin", type=float, default=0.03)
    preview = subcommands.add_parser(
        "corpus-preview", help="Check a bounded accepted-corpus batch without changing it"
    )
    preview.add_argument("--corpus-dir", required=True, type=Path)
    preview.add_argument("--output", required=True, type=Path)
    preview.add_argument("--limit", type=int, default=256)
    preview.add_argument("--margin", type=float, default=0.03)
    evaluate = subcommands.add_parser("evaluate", help="Compare with independently reviewed labels")
    evaluate.add_argument("--sample-dir", required=True, type=Path)
    evaluate.add_argument("--predictions", required=True, type=Path)
    evaluate.add_argument("--reviews", required=True, type=Path)
    args = parser.parse_args()

    if args.command in {"score", "corpus-preview"}:
        if args.command == "score":
            predictions, report = score_sample(
                args.sample_dir, JobBertEncoder(), ambiguity_margin=args.margin
            )
        else:
            predictions, report = score_frozen_corpus_preview(
                args.corpus_dir, JobBertEncoder(),
                limit=args.limit, ambiguity_margin=args.margin,
            )
        report.update({"model_id": MODEL_ID, "model_revision": MODEL_REVISION})
        output = args.output
        _write_once(output, "".join(
            json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n" for row in predictions
        ))
        _write_once(output.with_suffix(".metadata.json"),
                    json.dumps(report, indent=2, sort_keys=True) + "\n")
    else:
        report = evaluate_review(args.sample_dir, args.predictions, args.reviews)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
