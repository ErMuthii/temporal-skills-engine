"""Create a review sample, record human labels, and evaluate the splitter."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path

from skillgap.annotation.audit import audit_formats
from skillgap.annotation.boundary_benchmark import (
    import_predictions,
    prepare_benchmark,
    score_benchmark,
)
from skillgap.annotation.dataset import build_canonical_dataset, freeze_split
from skillgap.annotation.evaluation import evaluate_sample
from skillgap.annotation.groq_benchmark import run_groq_benchmark
from skillgap.annotation.refresh import audit_refresh, evaluate_boundaries
from skillgap.annotation.review import review_next
from skillgap.annotation.sampling import create_sample
from skillgap.annotation.scope_migration import backfill_scope_basis
from skillgap.annotation.skill_dataset import evaluate_skills, export_skill_dataset
from skillgap.annotation.suggestions import DEFAULT_MODEL, generate_suggestions
from skillgap.annotation.training import create_training_sample

DEFAULT_ALERTS = Path("data/staging/job_alert_emails.jsonl")
DEFAULT_CANDIDATES = Path("data/processed/vacancy_candidates.jsonl")
DEFAULT_QUARANTINE = Path("data/staging/quarantined_email_alerts.jsonl")
DEFAULT_SAMPLE = Path("data/annotations/review_sample.jsonl")
DEFAULT_LABELS = Path("data/annotations/alert_labels.jsonl")
DEFAULT_EVALUATION = Path("data/annotations/splitter_evaluation.json")
DEFAULT_AUDIT = Path("data/annotations/format_audit.json")
DEFAULT_SCOPE_BACKUP = Path("data/annotations/alert_labels.before_scope_basis.jsonl")
DEFAULT_SPLIT = Path("data/annotations/frozen_alert_split.jsonl")
DEFAULT_CANONICAL = Path("data/processed/canonical_vacancies.jsonl")
DEFAULT_QUALITY = Path("data/processed/canonical_quality_report.json")
DEFAULT_SKILL_SUGGESTIONS = Path("data/annotations/skill_suggestions.jsonl")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    refresh = commands.add_parser("refresh-audit", help="Rebuild separately and flag stale labels")
    refresh.add_argument("--data-root", type=Path, default=Path("data"))
    boundaries = commands.add_parser(
        "evaluate-boundaries", help="Compare isolated boundary proposals"
    )
    boundaries.add_argument("--data-root", type=Path, default=Path("data"))
    benchmark = commands.add_parser(
        "benchmark-prepare", help="Freeze an offline development comparison"
    )
    benchmark.add_argument("--data-root", type=Path, default=Path("data"))
    benchmark.add_argument("--target", type=int, default=16)
    benchmark.add_argument("--calibration", type=int, default=4)
    benchmark.add_argument("--seed", type=int, default=2026)
    groq = commands.add_parser(
        "benchmark-groq", help="Preflight or explicitly send frozen boundary requests to Groq"
    )
    groq.add_argument("--benchmark", type=Path, required=True)
    groq.add_argument("--cohort", choices=("calibration", "comparison"), default="calibration")
    groq.add_argument(
        "--send", action="store_true", help="Authorize cloud requests for this cohort"
    )
    groq.add_argument("--output", type=Path)
    groq.add_argument("--interval-seconds", type=float, default=65)
    groq.add_argument("--max-input-chars", type=int, default=18_000)
    imported = commands.add_parser(
        "benchmark-import", help="Validate and score an external prediction JSONL"
    )
    imported.add_argument("--benchmark", type=Path, required=True)
    imported.add_argument("--predictions", type=Path, required=True)
    imported.add_argument("--provider", required=True)
    imported.add_argument("--model", required=True)
    imported.add_argument("--prompt-sha256", required=True)
    imported.add_argument("--cost-usd", type=float)
    imported.add_argument("--elapsed-seconds", type=float)
    scored = commands.add_parser("benchmark-score", help="Rescore a frozen benchmark")
    scored.add_argument("--benchmark", type=Path, required=True)
    scored.add_argument("--run", type=Path)
    scored.add_argument("--boundary-tolerance-lines", type=int, default=2)

    sample = commands.add_parser("sample", help="Create a reproducible review sample")
    sample.add_argument("--alerts", type=Path, default=DEFAULT_ALERTS)
    sample.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    sample.add_argument("--quarantine", type=Path, default=DEFAULT_QUARANTINE)
    sample.add_argument("--output", type=Path, default=DEFAULT_SAMPLE)
    sample.add_argument("--target", type=int, default=60)
    sample.add_argument("--seed", type=int, default=42)
    sample.add_argument("--force", action="store_true", help="Replace an existing sample")
    training = commands.add_parser(
        "training-sample", help="Prepare or extend a frozen training-only review batch"
    )
    training.add_argument("--data-root", type=Path, default=Path("data"))
    training.add_argument("--target", type=int, default=20)
    training.add_argument("--seed", type=int, default=2026)

    review = commands.add_parser("review", help="Label sampled alerts one at a time")
    review.add_argument("--alerts", type=Path, default=DEFAULT_ALERTS)
    review.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    review.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    review.add_argument("--max-items", type=int, default=1)
    review.add_argument("--message-key", type=str)
    review.add_argument("--stratum", choices=("fallback", "explicit_multi", "explicit_single"))
    review.add_argument("--replace", action="store_true", help="Revise an existing label")

    evaluate = commands.add_parser("evaluate", help="Compare predictions with human labels")
    evaluate.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    evaluate.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    evaluate.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    evaluate.add_argument("--output", type=Path, default=DEFAULT_EVALUATION)
    evaluate.add_argument("--boundary-tolerance-lines", type=int, default=2)

    audit = commands.add_parser("audit", help="Count layout cues without exposing alert content")
    audit.add_argument("--alerts", type=Path, default=DEFAULT_ALERTS)
    audit.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    audit.add_argument("--output", type=Path, default=DEFAULT_AUDIT)
    audit.add_argument(
        "--mbox", type=Path, help="Optionally include original MIME/HTML layout cues"
    )
    backfill = commands.add_parser(
        "backfill-scope-basis", help="Mark legacy Kenya labels as source-curated"
    )
    backfill.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    backfill.add_argument("--backup", type=Path, default=DEFAULT_SCOPE_BACKUP)
    backfill.add_argument("--apply", action="store_true", help="Back up and update labels")
    freeze = commands.add_parser("freeze-split", help="Freeze development and held-out alerts")
    freeze.add_argument("--alerts", type=Path, default=DEFAULT_ALERTS)
    freeze.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    freeze.add_argument("--quarantine", type=Path, default=DEFAULT_QUARANTINE)
    freeze.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    freeze.add_argument("--output", type=Path, default=DEFAULT_SPLIT)
    freeze.add_argument("--holdout-target", type=int, default=40)
    freeze.add_argument("--seed", type=int, default=2026)
    dataset = commands.add_parser("build-dataset", help="Build reviewed canonical vacancies")
    dataset.add_argument("--alerts", type=Path, default=DEFAULT_ALERTS)
    dataset.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    dataset.add_argument("--quarantine", type=Path, default=DEFAULT_QUARANTINE)
    dataset.add_argument("--split", type=Path, default=DEFAULT_SPLIT)
    dataset.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    dataset.add_argument("--output", type=Path, default=DEFAULT_CANONICAL)
    dataset.add_argument("--report", type=Path, default=DEFAULT_QUALITY)
    dataset.add_argument("--additional-labels", type=Path, action="append", default=[])
    suggest = commands.add_parser("suggest-skills", help="Generate local GLiNER skill proposals")
    suggest.add_argument("--vacancies", type=Path, default=DEFAULT_CANONICAL)
    suggest.add_argument("--output", type=Path, default=DEFAULT_SKILL_SUGGESTIONS)
    suggest.add_argument("--model", default=DEFAULT_MODEL)
    suggest.add_argument("--revision")
    suggest.add_argument("--threshold", type=float, default=0.4)
    suggest.add_argument("--force", action="store_true")
    suggest.add_argument(
        "--partition", choices=("development", "train_pool"), default="development"
    )
    skill_evaluate = commands.add_parser(
        "evaluate-skills", help="Audit skill labels and evaluate independent proposal cohorts"
    )
    skill_evaluate.add_argument("--data-root", type=Path, default=Path("data"))
    skill_evaluate.add_argument(
        "--output", type=Path, default=Path("data/annotations/skill_evaluation.json")
    )
    skill_evaluate.add_argument(
        "--curation", type=Path, default=Path("data/annotations/skill_curation_queue.json")
    )
    skill_export = commands.add_parser(
        "export-skills", help="Freeze a versioned, source-bound skill annotation snapshot"
    )
    skill_export.add_argument("--data-root", type=Path, default=Path("data"))
    skill_export.add_argument(
        "--output-root", type=Path, default=Path("data/processed/skill_datasets")
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result: Mapping[str, object]
        if args.command == "refresh-audit":
            result = audit_refresh(args.data_root)
        elif args.command == "evaluate-boundaries":
            result = evaluate_boundaries(args.data_root)
        elif args.command == "benchmark-prepare":
            result = prepare_benchmark(
                args.data_root, target=args.target, calibration=args.calibration, seed=args.seed
            )
        elif args.command == "benchmark-groq":
            result = run_groq_benchmark(
                args.benchmark,
                cohort=args.cohort,
                send=args.send,
                output=args.output,
                interval_seconds=args.interval_seconds,
                max_input_chars=args.max_input_chars,
            )
        elif args.command == "benchmark-import":
            result = import_predictions(
                args.benchmark,
                args.predictions,
                provider=args.provider,
                model=args.model,
                prompt_sha256=args.prompt_sha256,
                cost_usd=args.cost_usd,
                elapsed_seconds=args.elapsed_seconds,
            )
        elif args.command == "benchmark-score":
            result = score_benchmark(
                args.benchmark, run=args.run, tolerance=args.boundary_tolerance_lines
            )
        elif args.command == "training-sample":
            result = create_training_sample(args.data_root, target=args.target, seed=args.seed)
        elif args.command == "sample":
            result = create_sample(
                args.alerts,
                args.candidates,
                args.quarantine,
                args.output,
                target=args.target,
                seed=args.seed,
                overwrite=args.force,
            )
        elif args.command == "review":
            result = review_next(
                args.alerts,
                args.sample,
                args.labels,
                max_items=args.max_items,
                message_key=args.message_key,
                stratum=args.stratum,
                replace=args.replace,
            )
        elif args.command == "evaluate":
            result = evaluate_sample(
                args.sample,
                args.labels,
                args.candidates,
                boundary_tolerance_lines=args.boundary_tolerance_lines,
                output_path=args.output,
            )
        elif args.command == "audit":
            result = audit_formats(args.alerts, args.sample, args.output, mbox_path=args.mbox)
        elif args.command == "freeze-split":
            result = freeze_split(
                args.alerts,
                args.candidates,
                args.quarantine,
                args.sample,
                args.output,
                holdout_target=args.holdout_target,
                seed=args.seed,
            )
        elif args.command == "build-dataset":
            result = build_canonical_dataset(
                args.alerts,
                args.candidates,
                args.quarantine,
                args.split,
                args.labels,
                args.output,
                args.report,
                additional_labels_paths=tuple(args.additional_labels),
            )
        elif args.command == "suggest-skills":
            result = generate_suggestions(
                args.vacancies,
                args.output,
                model_id=args.model,
                model_revision=args.revision,
                threshold=args.threshold,
                overwrite=args.force,
                partition=args.partition,
            )
        elif args.command == "evaluate-skills":
            skill_report = evaluate_skills(args.data_root, args.output, args.curation)
            result = {
                "evaluation_file": str(args.output),
                "curation_file": str(args.curation),
                "annotation_audit": {
                    key: value
                    for key, value in skill_report["annotation_audit"].items()
                    if key
                    not in {
                        "mapped_skill_mention_counts",
                        "boundary_whitespace_review",
                        "alias_mapping_review",
                        "vocabulary_coverage_review",
                    }
                },
                "review_flags": {
                    key: len(skill_report["annotation_audit"][key])
                    for key in (
                        "boundary_whitespace_review",
                        "alias_mapping_review",
                        "vocabulary_coverage_review",
                    )
                },
                "cohorts": {
                    name: {key: value for key, value in cohort.items() if key != "errors"}
                    for name, cohort in skill_report["cohorts"].items()
                },
                "interpretation": "Provisional partitioned diagnostics; adjudicate labels first. "
                "Assisted agreement is not independent accuracy.",
            }
        elif args.command == "export-skills":
            snapshot = export_skill_dataset(args.data_root, args.output_root)
            result = {
                key: snapshot[key]
                for key in (
                    "snapshot_directory",
                    "dataset_version",
                    "reused_existing_snapshot",
                    "counts",
                    "ready_for_model_training",
                    "ready_for_final_evaluation",
                )
            }
        else:
            result = backfill_scope_basis(args.labels, backup_path=args.backup, apply=args.apply)
    except (OSError, ValueError) as error:
        print(f"Annotation command failed: {error}", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print("Review ended; completed labels remain saved.", file=sys.stderr)
        return 130

    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
