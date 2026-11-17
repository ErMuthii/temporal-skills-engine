"""Colab-facing CLI; no PostgreSQL connection, API keys or model download required."""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import httpx

from skillgap.market.cloud import load_full_plan, prepare_full_plan, run_files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "plan", "run", "consolidate", "sample", "evaluate",
            "sample-eligibility", "evaluate-eligibility",
        ],
    )
    parser.add_argument("--drive-root", required=True, type=Path)
    parser.add_argument("--scratch-root", type=Path, default=Path("/content/openjob-scratch"))
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--max-files", type=int, default=2)
    parser.add_argument("--max-run-bytes", type=int, default=2_000_000_000)
    parser.add_argument("--max-total-bytes", type=int, default=60_000_000_000)
    parser.add_argument("--verify-raw", action="store_true")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--sample-dir", type=Path)
    parser.add_argument("--exclude-sample-dir", type=Path)
    parser.add_argument("--review-file", type=Path)
    parser.add_argument("--predictions-file", type=Path)
    parser.add_argument("--taxonomy-file", type=Path)
    parser.add_argument("--sample-count", type=int, default=48)
    parser.add_argument("--max-audit-files", type=int, default=9)
    parser.add_argument("--max-audit-bytes", type=int, default=2_000_000_000)
    parser.add_argument("--seed", default="independent-review-v1")
    args = parser.parse_args()
    try:
        if args.command == "plan":
            path = prepare_full_plan(args.drive_root)
            plan = load_full_plan(path)
            result = {
                "plan_path": str(path),
                "plan_id": plan["plan_id"],
                "file_counts": plan["file_counts"],
                "total_bytes": plan["total_bytes"],
                "largest_file_bytes": plan["largest_file_bytes"],
            }
        elif args.command == "run":
            if args.plan is None:
                raise ValueError("Supply --plan from the plan step")
            result = run_files(
                args.drive_root,
                args.scratch_root,
                args.plan,
                max_files=args.max_files,
                max_run_bytes=args.max_run_bytes,
                max_total_bytes=args.max_total_bytes,
                verify_raw=args.verify_raw,
            )
        elif args.command == "consolidate":
            if args.plan is None or args.start is None or args.end is None:
                raise ValueError("Consolidation requires --plan, --start and --end")
            from skillgap.market.cloud_corpus import consolidate_cloud_run

            result = consolidate_cloud_run(
                args.drive_root,
                args.scratch_root,
                args.plan,
                start=args.start,
                end=args.end,
                allow_partial=args.allow_partial,
            )
        elif args.command == "sample":
            if args.corpus is None:
                raise ValueError("Review sampling requires --corpus")
            from skillgap.market.cloud_eval import create_review_sample

            result = create_review_sample(
                args.corpus, args.drive_root / "evaluations",
                count=args.sample_count, seed=args.seed,
                exclude_sample_dir=args.exclude_sample_dir,
            )
        elif args.command == "evaluate":
            if args.sample_dir is None or args.review_file is None:
                raise ValueError("Evaluation requires --sample-dir and --review-file")
            from skillgap.market.cloud_eval import evaluate_review

            result = evaluate_review(
                args.sample_dir, args.review_file, args.predictions_file, args.taxonomy_file
            )
        elif args.command == "sample-eligibility":
            if args.plan is None or args.start is None or args.end is None:
                raise ValueError("Eligibility sampling requires --plan, --start and --end")
            from skillgap.market.eligibility_eval import create_eligibility_sample

            result = create_eligibility_sample(
                args.drive_root, args.plan, start=args.start, end=args.end,
                count=args.sample_count, max_files=args.max_audit_files,
                max_input_bytes=args.max_audit_bytes, seed=args.seed,
                allow_partial=args.allow_partial,
                exclude_sample_dir=args.exclude_sample_dir,
            )
        else:
            if args.sample_dir is None or args.review_file is None:
                raise ValueError("Eligibility evaluation requires --sample-dir and --review-file")
            from skillgap.market.eligibility_eval import evaluate_eligibility_review

            result = evaluate_eligibility_review(args.sample_dir, args.review_file)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, ImportError, httpx.HTTPError) as error:
        print(f"Cloud workflow failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error


if __name__ == "__main__":
    main()
