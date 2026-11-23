"""Public corpus audit, immutable freeze, import, extraction, and trend reports."""

import argparse
import asyncio
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.exc import SQLAlchemyError

from skillgap.core.config import settings
from skillgap.extraction.engine import ModelUnavailable
from skillgap.market.corpus import audit_kaggle, audit_openjob, digest_json, freeze_corpus
from skillgap.market.sources import fetch_audit_inputs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "fetch",
            "audit",
            "freeze",
            "import",
            "import-sidecar",
            "extract",
            "report",
            "warm-reports",
            "register-vocabulary",
            "cooccurrence-eval",
            "roles-assign",
            "nearest-eval",
            "pathway-model",
            "usage-clusters",
            "learning-tasks",
            "openjob-plan",
            "openjob-fetch",
            "openjob-audit",
            "openjob-freeze",
        ],
    )
    parser.add_argument("--data-root", type=Path, default=settings.annotation_data_root)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--corpus-id")
    parser.add_argument("--batch-id")
    parser.add_argument("--skill-id", action="append", help="Skill to index for learning tasks")
    snapshot = parser.add_mutually_exclusive_group()
    snapshot.add_argument("--all-skills", action="store_true", help="Build a learning snapshot")
    snapshot.add_argument("--prepare-pathways", action="store_true", help="Warm pathway totals")
    snapshot.add_argument("--export-snapshot", type=Path, help="Export learning results")
    snapshot.add_argument("--import-snapshot", type=Path, help="Import learning results")
    parser.add_argument("--rebuild", action="store_true",
                        help="pathway-model: train again even if this batch has a model")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2024, 7, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 7, 1))
    parser.add_argument("--max-postings", type=int, default=10000)
    parser.add_argument(
        "--method", choices=["dictionary", "gliner", "hybrid"], default="dictionary"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--threshold", type=float, default=0.4)
    parser.add_argument("--role")
    parser.add_argument("--country")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--taxonomy", type=Path)
    parser.add_argument("--rules-only", action="store_true")
    parser.add_argument("--audit-date", type=date.fromisoformat, action="append")
    parser.add_argument("--max-download-bytes", type=int, default=1_200_000_000)
    parser.add_argument("--max-file-bytes", type=int, default=250_000_000)
    parser.add_argument("--allow-sampled", action="store_true")
    parser.add_argument("--include-active", action="store_true")
    parser.add_argument("--top-n", type=int, default=30)
    parser.add_argument("--per-skill", type=int, default=400)
    args = parser.parse_args()
    root = args.data_root
    archive = root / "raw/global/kaggle-v1/dataset.zip"
    result: dict[str, Any]
    try:
        if args.command.startswith("openjob-"):
            result = openjob_command(args)
        elif args.command == "fetch":
            result = fetch_audit_inputs(root)
        elif args.command == "audit":
            result = {
                "kaggle": audit_kaggle(archive),
                "openjobdata": audit_openjob(
                    root / "raw/global/openjobdata/metadata.json",
                    root / "raw/global/openjobdata/legacy-2026-07-01.parquet",
                    root / "raw/global/openjobdata/legacy-full-2026-07-01.parquet",
                ),
                "decision": {
                    "selected_source": "Kaggle version 1, hnhiring only",
                    "reason": (
                        "Consistent historical hiring-post source with 24 complete months; "
                        "exclude mixed live ATS snapshots and noisy titles. OpenJobData "
                        "remains a later live-feed candidate; older event types are ambiguous."
                    ),
                    "scope": "International technical hiring posts; not a global census",
                },
            }
            output = root / "processed/global_audit/report.json"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(result, indent=2) + "\n")
        elif args.command == "freeze":
            path = freeze_corpus(
                archive,
                root / "processed/global_corpora",
                start=args.start,
                end=args.end,
                max_postings=args.max_postings,
            )
            result = {"corpus_path": str(path), **json.loads((path / "manifest.json").read_text())}
            (path.parent / "selected.json").write_text(
                json.dumps({"corpus_id": result["corpus_id"]}, indent=2) + "\n"
            )
        else:
            result = asyncio.run(database_command(args))
        print(json.dumps(result, indent=2, default=str))
    except (ValueError, FileNotFoundError, ImportError, ModelUnavailable, httpx.HTTPError) as error:
        print(f"Global workflow failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error
    except SQLAlchemyError as error:
        print(
            "Global database operation failed. Check PostgreSQL and run make migrate.",
            file=sys.stderr,
        )
        raise SystemExit(2) from error


def openjob_command(args: argparse.Namespace) -> dict[str, Any]:
    from skillgap.market.openjob import audit_coverage, freeze_openjob
    from skillgap.market.openjob_sources import fetch_plan, load_plan, prepare_plan

    if args.command == "openjob-plan":
        path = prepare_plan(args.data_root, dates=args.audit_date)
        plan = load_plan(path)
        return {"plan_path": str(path), **plan}
    if args.plan is None:
        raise ValueError("Supply --plan with the immutable acquisition plan path")
    if args.command == "openjob-fetch":
        return fetch_plan(
            args.data_root,
            args.plan,
            max_bytes=args.max_download_bytes,
            max_file_bytes=args.max_file_bytes,
        )
    if args.command == "openjob-audit":
        path = audit_coverage(args.data_root, args.plan)
        report = json.loads(path.read_text())
        return {
            "report_file": str(path),
            "plan_id": report["plan_id"],
            "dates": report["dates"],
            "scope": report["scope"],
            "files": [
                {
                    key: row.get(key, 0)
                    for key in (
                        "path",
                        "schema",
                        "rows",
                        "technical_title_rows",
                        "eligible_rows",
                        "technical_description_coverage_pct",
                        "events",
                        "issues",
                    )
                }
                for row in report["files"]
            ],
            "paired_description_recovery": report["paired_description_recovery"],
        }
    path = freeze_openjob(
        args.data_root,
        args.plan,
        start=args.start,
        end=args.end,
        max_postings=args.max_postings,
        allow_sampled=args.allow_sampled,
        include_active=args.include_active,
    )
    # Never switch the selected prototype corpus implicitly.
    manifest = json.loads((path / "manifest.json").read_text())
    return {
        "corpus_path": str(path),
        "corpus_id": manifest["corpus_id"],
        "posting_count": manifest["posting_count"],
        "by_month": manifest["by_month"],
        "scope": manifest["scope"],
        "selected_corpus_changed": False,
    }


def selected_corpus(root: Path) -> tuple[str, Path]:
    pointer = root / "processed/global_corpora/selected.json"
    corpus_id = json.loads(pointer.read_text())["corpus_id"]
    if not re.fullmatch(r"[a-f0-9]{64}", corpus_id):
        raise ValueError("Invalid selected corpus ID")
    return corpus_id, pointer.parent / corpus_id


async def register_vocabulary_file(session: Any, path: Path | None) -> dict[str, Any]:
    """Store a taxonomy snapshot, refusing one that differs from what its batches hashed."""
    from sqlalchemy import select

    from skillgap.database.models import MarketBatch
    from skillgap.market.vocabulary_store import (
        read_vocabulary_file,
        register_vocabulary,
        vocabulary_digest,
    )

    if path is None:
        raise ValueError("Supply --taxonomy with the snapshot's taxonomy.json")
    vocabulary = read_vocabulary_file(path)
    digest = vocabulary_digest(vocabulary)
    batches = [
        batch for batch in await session.scalars(select(MarketBatch))
        if batch.config.get("taxonomy_version") == vocabulary.version
    ]
    if any(batch.config.get("taxonomy_sha256") != digest for batch in batches):
        raise ValueError(
            f"{path} is not the {vocabulary.version} vocabulary its batches were extracted with"
        )
    result = await register_vocabulary(session, vocabulary)
    await session.commit()
    return {**result, "matching_batches": [batch.batch_id for batch in batches]}


async def cooccurrence_evaluation(session: Any, batch_id: str, root: Path) -> dict[str, Any]:
    """Held-out hit@5 of learn-alongside (max, mean) against popularity, per pathway."""
    from sqlalchemy import select

    from skillgap.database.models import MarketPostingSkillSet
    from skillgap.market.cooccurrence import evaluate_alongside
    from skillgap.market.skill_sets import ensure_skill_sets

    await ensure_skill_sets(session, batch_id)
    by_role: dict[str, dict[str, list[str]]] = {}
    for key, role, skills in await session.execute(
        select(MarketPostingSkillSet.posting_key, MarketPostingSkillSet.role_family,
               MarketPostingSkillSet.skill_ids)
        .where(MarketPostingSkillSet.batch_id == batch_id)
    ):
        by_role.setdefault(role, {})[key] = skills
    result = {
        "batch_id": batch_id,
        "pathways": {role: evaluate_alongside(sets) for role, sets in sorted(by_role.items())},
    }
    output = root / "processed/cooccurrence_eval" / f"{batch_id}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    return {"report_file": str(output), **result}


async def nearest_evaluation(session: Any, batch_id: str, root: Path) -> dict[str, Any]:
    """Macro-F1 of nearest-profile cosine against logistic regression for pathways."""
    from sqlalchemy import select

    from skillgap.database.models import MarketPostingSkillSet
    from skillgap.market.nearest import evaluate_nearest
    from skillgap.market.skill_sets import ensure_skill_sets

    await ensure_skill_sets(session, batch_id)
    rows = (await session.execute(
        select(MarketPostingSkillSet.posting_key, MarketPostingSkillSet.role_family,
               MarketPostingSkillSet.skill_ids)
        .where(MarketPostingSkillSet.batch_id == batch_id)
    )).all()
    result = {"batch_id": batch_id, **evaluate_nearest([tuple(row) for row in rows])}
    output = root / "processed/nearest_eval" / f"{batch_id}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    return {"report_file": str(output), **result}


async def database_command(args: argparse.Namespace) -> dict[str, Any]:
    from skillgap.database.session import SessionFactory, engine
    from skillgap.market.cooccurrence import ensure_pairs
    from skillgap.market.role_store import ensure_role_profiles, store_roles
    from skillgap.market.service import batch_extract, import_corpus
    from skillgap.market.sidecar import import_cloud_sidecar
    from skillgap.market.skill_sets import ensure_skill_sets
    from skillgap.market.statistics import trend_report, warm_pathway_reports

    try:
        async with SessionFactory() as session:
            if args.command == "import":
                path = args.corpus or selected_corpus(args.data_root)[1]
                return await import_corpus(session, path)
            if args.command == "import-sidecar":
                path = args.corpus or selected_corpus(args.data_root)[1]
                return await import_cloud_sidecar(session, path)
            if args.command == "roles-assign":
                corpus_id = args.corpus_id or selected_corpus(args.data_root)[0]
                encoder, revision = None, None
                if not args.rules_only:
                    from skillgap.market.role_matcher import MODEL_REVISION, JobBertEncoder

                    encoder, revision = JobBertEncoder().encode, MODEL_REVISION
                return await store_roles(session, corpus_id, encoder, revision)
            if args.command == "register-vocabulary":
                return await register_vocabulary_file(session, args.taxonomy)
            if args.command == "extract":
                corpus_id = args.corpus_id or selected_corpus(args.data_root)[0]
                result = await batch_extract(
                    session, corpus_id, args.method, args.threshold, limit=args.limit
                )
                pointer = args.data_root / "processed/global_corpora/latest_batch.json"
                pointer.parent.mkdir(parents=True, exist_ok=True)
                pointer.write_text(json.dumps(result, indent=2) + "\n")
                return result
            if not args.batch_id:
                pointer = args.data_root / "processed/global_corpora/latest_batch.json"
                last = json.loads(pointer.read_text())
                if last["corpus_id"] != selected_corpus(args.data_root)[0]:
                    raise ValueError("Run extraction for the selected corpus before reporting")
                args.batch_id = last["batch_id"]
            if args.command == "warm-reports":
                roles = await warm_pathway_reports(session, args.batch_id)
                await trend_report(session, args.batch_id)
                await session.commit()
                skill_sets = await ensure_skill_sets(session, args.batch_id)
                pairs = await ensure_pairs(session, args.batch_id)
                role_version = await ensure_role_profiles(session, args.batch_id)
                return {"batch_id": args.batch_id, "cached_pathways": roles, "all_skills": True,
                        "posting_skill_sets": skill_sets, "skill_pairs": pairs,
                        "role_profiles": role_version}
            if args.command == "pathway-model":
                from skillgap.market.pathway_model import build_pathway_model

                return await build_pathway_model(session, args.batch_id,
                                                 rebuild=args.rebuild)
            if args.command == "nearest-eval":
                return await nearest_evaluation(session, args.batch_id, args.data_root)
            if args.command == "learning-tasks":
                from skillgap.market.learning_task_store import (
                    build_learning_task_index,
                    build_learning_task_snapshot,
                    prepare_learning_task_pathways,
                )

                if args.export_snapshot or args.import_snapshot:
                    from skillgap.market.learning_task_bundle import (
                        export_learning_tasks,
                        import_learning_tasks,
                    )

                    if args.export_snapshot:
                        return await export_learning_tasks(
                            session, args.batch_id, args.export_snapshot,
                        )
                    return await import_learning_tasks(session, args.batch_id, args.import_snapshot)
                if args.prepare_pathways:
                    return await prepare_learning_task_pathways(session, args.batch_id)
                if args.all_skills:
                    result = await build_learning_task_snapshot(
                        session, args.batch_id,
                        progress=lambda count: print(
                            f"{count:,} postings scanned", file=sys.stderr, flush=True,
                        ),
                    )
                    if result["state"] == "ready":
                        result.update(await prepare_learning_task_pathways(session, args.batch_id))
                    return result
                if not args.skill_id:
                    raise ValueError("Use --skill-id at least once to build learning task evidence")
                return {
                    skill_id: await build_learning_task_index(session, args.batch_id, skill_id)
                    for skill_id in args.skill_id
                }
            if args.command == "usage-clusters":
                from skillgap.market.usage_clusters import UsageEncoder
                from skillgap.market.usage_store import build_usage_clusters

                usage_encoder = UsageEncoder()
                return await build_usage_clusters(
                    session, args.batch_id, usage_encoder, usage_encoder.revision,
                    top_n=args.top_n, per_skill=args.per_skill,
                )
            if args.command == "cooccurrence-eval":
                return await cooccurrence_evaluation(session, args.batch_id, args.data_root)
            report = await trend_report(
                session, args.batch_id, role=args.role, country=args.country
            )
            await session.commit()
            filters_hash = digest_json({"role": args.role, "country": args.country})[:12]
            output = (
                args.data_root / "processed/global_reports" / f"{args.batch_id}-{filters_hash}.json"
            )
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2) + "\n")
            return {
                "report_file": str(output),
                "corpus_id": report["corpus_id"],
                "batch_id": report["batch_id"],
                "batch_status": report["batch_status"],
                "total_postings": report["total_postings"],
                "processed_postings": report["processed_postings"],
                "period_count": len(report["periods"]),
                "skill_count": len(report["skills"]),
                "latest_period": report["periods"][-1] if report["periods"] else None,
                "top_skills_latest_period": [
                    {"skill_id": row["skill_id"], "name": row["name"], **row["periods"][-1]}
                    for row in sorted(
                        report["skills"],
                        key=lambda row: -row["periods"][-1]["postings_mentioning_skill"],
                    )[:10]
                ],
            }
    finally:
        await engine.dispose()


if __name__ == "__main__":
    main()
