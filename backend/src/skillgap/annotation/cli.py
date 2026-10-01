"""Create a review sample, record human labels, and evaluate the splitter."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path

from skillgap.annotation.audit import audit_formats
from skillgap.annotation.evaluation import evaluate_sample
from skillgap.annotation.review import review_next
from skillgap.annotation.sampling import create_sample
from skillgap.annotation.scope_migration import backfill_scope_basis

DEFAULT_ALERTS = Path("data/staging/job_alert_emails.jsonl")
DEFAULT_CANDIDATES = Path("data/processed/vacancy_candidates.jsonl")
DEFAULT_QUARANTINE = Path("data/staging/quarantined_email_alerts.jsonl")
DEFAULT_SAMPLE = Path("data/annotations/review_sample.jsonl")
DEFAULT_LABELS = Path("data/annotations/alert_labels.jsonl")
DEFAULT_EVALUATION = Path("data/annotations/splitter_evaluation.json")
DEFAULT_AUDIT = Path("data/annotations/format_audit.json")
DEFAULT_SCOPE_BACKUP = Path("data/annotations/alert_labels.before_scope_basis.jsonl")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    sample = commands.add_parser("sample", help="Create a reproducible review sample")
    sample.add_argument("--alerts", type=Path, default=DEFAULT_ALERTS)
    sample.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    sample.add_argument("--quarantine", type=Path, default=DEFAULT_QUARANTINE)
    sample.add_argument("--output", type=Path, default=DEFAULT_SAMPLE)
    sample.add_argument("--target", type=int, default=60)
    sample.add_argument("--seed", type=int, default=42)
    sample.add_argument("--force", action="store_true", help="Replace an existing sample")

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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result: Mapping[str, object]
        if args.command == "sample":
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
