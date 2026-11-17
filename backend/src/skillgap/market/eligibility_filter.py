"""Restartable raw-archive scoring and disk-backed consolidation, without title admission."""

import argparse
import fcntl
import gzip
import hashlib
import json
import math
import os
import shutil
import sqlite3
import tempfile
import time
from collections import Counter
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.cloud import load_full_plan
from skillgap.market.corpus import digest_json
from skillgap.market.eligibility_policy import load_model
from skillgap.market.eligibility_training import _write, prepare_text, score_records
from skillgap.market.openjob import adapt_row, schema_family
from skillgap.market.openjob_sources import repository_url
from skillgap.market.sources import download

VERSION = "broad-tech-archive-filter/v2"
COMPATIBLE_V1 = "225798548b445c4fd9ce5ee53f0d45045977d40972041c3ca2d3535e2d565305"
PRIORITIES = {"outside_date_window": 0, "rejected": 1, "unresolved": 2, "retained": 3}


def _free_disk(path: Path, required: int = 1_000_000_000) -> None:
    if shutil.disk_usage(path).free < required:
        raise ValueError("Insufficient consolidation disk; scored source checkpoints are preserved")


def _body_tables(db: sqlite3.Connection) -> None:
    for table in ("body_refs", "body_pending"):
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {table} (key TEXT PRIMARY KEY, priority INTEGER, "
            "score REAL, source_index INTEGER, ordinal INTEGER, file_id TEXT)"
        )
    db.execute("CREATE TABLE IF NOT EXISTS body_files (file_id TEXT PRIMARY KEY, sha TEXT)")


def _remember_body(db: sqlite3.Connection, table: str, row: tuple[Any, ...]) -> None:
    db.execute(
        f"INSERT INTO {table} VALUES (?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
        "priority=excluded.priority,score=excluded.score,source_index=excluded.source_index,"
        "ordinal=excluded.ordinal,file_id=excluded.file_id WHERE "
        f"excluded.priority>{table}.priority OR (excluded.priority={table}.priority AND "
        f"(excluded.score>{table}.score OR (excluded.score={table}.score AND "
        f"(excluded.source_index<{table}.source_index OR "
        f"(excluded.source_index={table}.source_index AND excluded.ordinal<{table}.ordinal)))))",
        row,
    )


def _body_row(record: dict[str, Any], index: int, file_id: str) -> tuple[Any, ...]:
    score = record["eligibility_score"]
    return (
        record["posting_key"],
        PRIORITIES[record["decision"]],
        score if score is not None else -1.0,
        index,
        record["source_row_ordinal"],
        file_id,
    )


def _seed_bodies(db: sqlite3.Connection, part: Path, file_id: str, index: int, sha: str) -> None:
    if db.execute("SELECT 1 FROM body_files WHERE file_id=? AND sha=?", (file_id, sha)).fetchone():
        return
    db.execute("DELETE FROM body_refs WHERE file_id=?", (file_id,))
    with gzip.open(part, "rt", encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            if "description_text" in record:
                _remember_body(db, "body_refs", _body_row(record, index, file_id))
    db.execute("INSERT OR REPLACE INTO body_files VALUES (?,?)", (file_id, sha))
    db.commit()


def load_policy(path: Path, model_sha: str) -> dict[str, Any]:
    policy: dict[str, Any] = json.loads(path.read_text())
    identity = {k: v for k, v in policy.items() if k != "policy_id"}
    if digest_json(identity) != policy.get("policy_id") or policy["model_sha256"] != model_sha:
        raise ValueError("Policy identity/model mismatch")
    if not 0 <= policy["cutoff"] <= 0.5:
        raise ValueError("Expected a recall-oriented cutoff between zero and 0.5")
    return policy


def _normalized(
    raw: dict[str, Any],
    entry: dict[str, Any],
    plan: dict[str, Any],
    ordinal: int,
    start: date,
    end: date,
) -> tuple[dict[str, Any], bool]:
    row = adapt_row(raw, entry, plan)
    key = (
        digest_json([plan["repository"], row.lifecycle_id])
        if row.posting_id
        else digest_json(["unresolved_row", entry["sha256"], ordinal])
    )
    record = {
        "schema_version": "broad-tech-candidate/v1",
        "posting_key": key,
        "posting_id": row.posting_id,
        "lifecycle_id": row.lifecycle_id,
        "lifecycle_quality": row.lifecycle_quality,
        "title": row.title,
        "description_text": row.description,
        "text_sha256": hashlib.sha256(row.description.encode()).hexdigest(),
        "posted_at": row.posted_at.isoformat() if row.posted_at else None,
        "observed_at": row.observed_at.isoformat() if row.observed_at else None,
        "company_id": row.company_id,
        "provider": row.provider,
        "country": row.country,
        "source_url": row.source_url,
        "source_revision": plan["revision"],
        "source_file_path": entry["path"],
        "source_file_sha256": entry["sha256"],
        "source_row_sha256": row.raw_sha256,
        "source_row_ordinal": ordinal,
        "issues": row.issues,
        "eligibility_score": None,
    }
    if row.posted_at and not start <= row.posted_at.date() < end:
        record.update(decision="outside_date_window", reason="source_posted_at_outside_window")
        record.pop("description_text")
        return record, False
    reasons = []
    if not row.posting_id or not row.title:
        reasons.append("missing_identity_or_title")
    if not row.posted_at:
        reasons.append("missing_valid_posting_date")
    if not row.usable_text:
        reasons.append("missing_short_or_oversize_description")
    reasons.extend(
        issue for issue in row.issues if issue in {"lifecycle_mismatch", "unknown_event_type"}
    )
    if reasons:
        record.update(decision="unresolved", reason=",".join(reasons))
        if len(row.description) > 50000:
            record["description_text"] = row.description[:50000]
            record["description_truncated"] = True
        return record, False
    return record, True


def _score_part(
    source: Path,
    destination: Path,
    entry: dict[str, Any],
    plan: dict[str, Any],
    bundle: Any,
    db: sqlite3.Connection,
    cutoff: float,
    *,
    batch_size: int,
    start: date,
    end: date,
    uncertain_inputs: set[str] | None = None,
    policy_id: str = "",
    model_sha: str = "",
    source_index: int = 0,
    file_id: str = "",
) -> dict[str, Any]:
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    parquet = pq.ParquetFile(source)
    columns = set(parquet.schema_arrow.names)
    schema_family(columns, set())
    counts: Counter[str] = Counter()
    histogram: Counter[str] = Counter()
    ordinal = 0
    db.execute("DELETE FROM body_pending")
    db.execute("DELETE FROM body_refs WHERE file_id=?", (file_id,))
    with gzip.open(destination, "wt", encoding="utf-8", compresslevel=3) as stream:
        for batch in parquet.iter_batches(batch_size=batch_size):
            raw_rows = batch.to_pylist()
            schema_family(
                columns, {str(r["schema_version"]) for r in raw_rows if r.get("schema_version")}
            )
            records = []
            pending: dict[str, dict[str, Any]] = {}
            for raw in raw_rows:
                record, usable = _normalized(raw, entry, plan, ordinal, start, end)
                record.update(retention_policy_id=policy_id, classifier_model_sha256=model_sha)
                ordinal += 1
                if usable:
                    evidence = {
                        "title": record["title"],
                        "description_text": prepare_text(record["description_text"]),
                    }
                    evidence_id = digest_json([evidence["title"], evidence["description_text"]])
                    record["input_sha256"] = evidence_id
                    cached = db.execute(
                        "SELECT score FROM scores WHERE input_sha = ?", (evidence_id,)
                    ).fetchone()
                    if cached:
                        record["eligibility_score"] = cached[0]
                        counts["cached_scores"] += 1
                    else:
                        pending[evidence_id] = evidence
                records.append((record, usable))
            if pending:
                scored = dict(
                    zip(pending, score_records(bundle, list(pending.values())), strict=True)
                )
                if not all(math.isfinite(p) and 0 <= p <= 1 for p in scored.values()):
                    raise ValueError("Classifier returned an invalid score")
                db.executemany("INSERT OR IGNORE INTO scores VALUES (?, ?)", list(scored.items()))
                counts["new_model_scores"] += len(scored)
            else:
                scored = {}
            for record, usable in records:
                if usable:
                    score = record["eligibility_score"]
                    if score is None:
                        score = scored[record["input_sha256"]]
                    record["eligibility_score"] = score
                    record["decision"] = "retained" if score >= cutoff else "rejected"
                    record["reason"] = "classifier_score"
                    if record["input_sha256"] in (uncertain_inputs or set()):
                        record.update(decision="unresolved", reason="training_label_uncertain")
                    histogram[f"{min(99, int(score * 100)):02d}"] += 1
                    if record["decision"] == "rejected":
                        record.pop("description_text")
                counts["source_rows"] += 1
                counts[record["decision"]] += 1
                if "description_text" in record:
                    body = _body_row(record, source_index, file_id)
                    rank = (body[1], body[2], -body[3], -body[4])
                    owners = db.execute(
                        "SELECT priority,score,source_index,ordinal FROM body_refs WHERE key=? "
                        "UNION ALL SELECT priority,score,source_index,ordinal "
                        "FROM body_pending WHERE key=?",
                        (body[0], body[0]),
                    ).fetchall()
                    if any((r[0], r[1], -r[2], -r[3]) >= rank for r in owners):
                        record.pop("description_text")
                        record["description_omitted_duplicate_version"] = True
                        counts["omitted_duplicate_descriptions"] += 1
                    else:
                        _remember_body(db, "body_pending", body)
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            db.commit()
            if ordinal % (batch_size * 100) == 0:
                print(
                    f"  {ordinal:,} source rows scored; retained {counts['retained']:,}", flush=True
                )
    return {"counts": dict(counts), "score_histogram_event_rows": dict(histogram)}


def _download(entry: dict[str, Any], plan: dict[str, Any], target: Path) -> None:
    for attempt in range(4):
        try:
            download(repository_url(entry["path"], plan["revision"]), target, entry["bytes"])
            return
        except (httpx.HTTPError, OSError):
            if attempt == 3:
                raise
            time.sleep(min(30, 2 ** (attempt + 1)))


def _consolidate(
    base: Path, entries: list[dict[str, Any]], db: sqlite3.Connection
) -> dict[str, Any]:
    """Consolidate source pointers using the project's scratch-SQLite pattern."""
    db.execute("DROP TABLE IF EXISTS candidates")
    db.execute(
        "CREATE TABLE candidates (key TEXT PRIMARY KEY, posting_id TEXT, quality TEXT, "
        "duplicate_key TEXT, decision TEXT, priority INTEGER, score REAL, part TEXT, "
        "ordinal INTEGER, min_date TEXT, max_date TEXT, shadowed INTEGER DEFAULT 0, "
        "duplicate INTEGER DEFAULT 0)"
    )
    priorities = PRIORITIES
    columns = (
        "posting_id",
        "quality",
        "duplicate_key",
        "decision",
        "priority",
        "score",
        "part",
        "ordinal",
    )
    choose_new = (
        "(excluded.priority>candidates.priority OR "
        "(excluded.priority=candidates.priority AND excluded.score>candidates.score))"
    )
    updates = ", ".join(
        f"{field}=CASE WHEN {choose_new} THEN excluded.{field} ELSE candidates.{field} END"
        for field in columns
    )
    merge = (
        "INSERT INTO candidates (key,posting_id,quality,duplicate_key,decision,"
        "priority,score,part,ordinal,min_date,max_date) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
        "min_date=min(coalesce(candidates.min_date,excluded.min_date),"
        "coalesce(excluded.min_date,candidates.min_date)), "
        "max_date=max(coalesce(candidates.max_date,excluded.max_date),"
        "coalesce(excluded.max_date,candidates.max_date)), " + updates
    )
    scratch = Path(db.execute("PRAGMA database_list").fetchone()[2]).parent
    for entry in entries:
        _free_disk(scratch)
        file_id = digest_json([entry["path"], entry["sha256"]])
        with gzip.open(base / "parts" / f"{file_id}.jsonl.gz", "rt", encoding="utf-8") as stream:
            for ordinal, line in enumerate(stream):
                row = json.loads(line)
                duplicate_key = digest_json(
                    [
                        row["company_id"] or row["posting_id"] or row["posting_key"],
                        row["title"].strip().casefold(),
                        row["text_sha256"],
                    ]
                )
                score = row["eligibility_score"] if row["eligibility_score"] is not None else -1.0
                db.execute(
                    merge,
                    (
                        row["posting_key"],
                        row["posting_id"],
                        row["lifecycle_quality"],
                        duplicate_key,
                        row["decision"],
                        priorities[row["decision"]],
                        score,
                        file_id,
                        ordinal,
                        row["posted_at"],
                        row["posted_at"],
                    ),
                )
        db.commit()
        print(f"Consolidated source: {entry['path']}", flush=True)
    identities = db.execute("SELECT count(*) FROM candidates").fetchone()[0]
    _free_disk(scratch, 1_000_000_000 + identities * 240)
    db.execute("CREATE INDEX IF NOT EXISTS candidates_posting ON candidates(posting_id,quality)")
    db.execute("CREATE INDEX IF NOT EXISTS candidates_part ON candidates(part,ordinal)")
    db.execute(
        "UPDATE candidates SET shadowed=1 WHERE quality!='explicit' AND posting_id!='' "
        "AND EXISTS (SELECT 1 FROM candidates x WHERE x.posting_id=candidates.posting_id "
        "AND x.quality='explicit' AND x.duplicate_key=candidates.duplicate_key "
        "AND x.priority>=candidates.priority)"
    )
    db.execute("DROP TABLE IF EXISTS canonical_text")
    db.execute("CREATE TABLE canonical_text (duplicate_key TEXT PRIMARY KEY, key TEXT)")
    db.execute(
        "INSERT INTO canonical_text SELECT duplicate_key,min(key) FROM candidates "
        "WHERE shadowed=0 AND decision='retained' GROUP BY duplicate_key"
    )
    db.execute(
        "UPDATE candidates SET duplicate=1 WHERE shadowed=0 AND decision='retained' "
        "AND key!=(SELECT key FROM canonical_text t WHERE t.duplicate_key=candidates.duplicate_key)"
    )
    db.commit()
    totals: Counter[str] = Counter()
    by_month: Counter[str] = Counter()
    names = ("retained", "rejected", "unresolved", "outside_date_window")
    with ExitStack() as stack:
        destinations = {
            name: stack.enter_context(
                gzip.open(base / f"{name}.jsonl.gz.partial", "wt", encoding="utf-8")
            )
            for name in names
        }
        for entry in entries:
            _free_disk(base)
            file_id = digest_json([entry["path"], entry["sha256"]])
            winners = {
                r[0]: r[1:]
                for r in db.execute(
                    "SELECT ordinal,min_date,max_date,shadowed,duplicate "
                    "FROM candidates WHERE part=?",
                    (file_id,),
                )
            }
            with gzip.open(
                base / "parts" / f"{file_id}.jsonl.gz", "rt", encoding="utf-8"
            ) as stream:
                for ordinal, line in enumerate(stream):
                    if ordinal not in winners:
                        continue
                    first, last, shadowed, duplicate = winners[ordinal]
                    if shadowed or duplicate:
                        totals[
                            "legacy_shadowed" if shadowed else "same_company_exact_text_duplicates"
                        ] += 1
                        continue
                    row = json.loads(line)
                    if (
                        row["decision"] in {"retained", "unresolved"}
                        and "description_text" not in row
                    ):
                        raise ValueError(
                            "Selected lifecycle version is missing its full description"
                        )
                    row["posted_date_conflict"] = bool(first and last and first != last)
                    totals["date_conflicts"] += row["posted_date_conflict"]
                    destinations[row["decision"]].write(json.dumps(row, ensure_ascii=False) + "\n")
                    totals[row["decision"]] += 1
                    if row["decision"] == "retained" and row["posted_at"]:
                        by_month[row["posted_at"][:7]] += 1
    for name in destinations:
        (base / f"{name}.jsonl.gz.partial").replace(base / f"{name}.jsonl.gz")
    return {
        "counts": dict(totals),
        "retained_by_posting_month": dict(sorted(by_month.items())),
        "unique_lifecycle_or_unresolved_keys": db.execute(
            "SELECT count(*) FROM candidates"
        ).fetchone()[0],
        "outputs": {
            name: {"path": f"{name}.jsonl.gz", "sha256": sha256_file(base / f"{name}.jsonl.gz")}
            for name in destinations
        },
    }


def run_archive(
    model_dir: Path,
    policy_path: Path,
    plan_path: Path,
    output_root: Path,
    scratch_root: Path,
    *,
    drive_root: Path | None = None,
    source_mode: str = "origin",
    max_files: int | None = None,
    batch_size: int = 128,
    resume_run: Path | None = None,
) -> dict[str, Any]:
    if (
        source_mode not in {"drive", "origin"}
        or not 1 <= batch_size <= 1024
        or (max_files is not None and max_files < 1)
    ):
        raise ValueError("Invalid archive run bounds")
    if source_mode == "drive" and drive_root is None:
        raise ValueError("Drive mode requires a Drive root")
    bundle, model = load_model(model_dir)
    policy = load_policy(policy_path, model["model_sha256"])
    plan = load_full_plan(plan_path)
    from skillgap.market import eligibility_training, openjob

    identity = {
        "version": VERSION,
        "worker_sha256": sha256_file(Path(__file__)),
        "adapter_sha256": sha256_file(Path(openjob.__file__)),
        "scoring_sha256": sha256_file(Path(eligibility_training.__file__)),
        "model_sha256": model["model_sha256"],
        "policy_id": policy["policy_id"],
        "plan_id": plan["plan_id"],
        "start": "2025-01-01",
        "end_exclusive": (
            date.fromisoformat(plan["active_as_of"][:10]) + timedelta(days=1)
        ).isoformat(),
        "lifecycle_policy": (
            "retain if any observed version passes; choose highest-scoring retained version"
        ),
        "text_deduplication": (
            "same company + title + exact description; can merge identical vacancies"
        ),
    }
    execution_identity = dict(identity)

    def compatible(previous: dict[str, Any]) -> bool:
        ignored = {"worker_sha256", "version"}
        known_v1 = (
            previous.get("version") == "broad-tech-archive-filter/v1"
            and previous.get("worker_sha256") == COMPATIBLE_V1
        )
        return {k: v for k, v in previous.items() if k not in ignored} == {
            k: v for k, v in identity.items() if k not in ignored
        } and (known_v1 or previous.get("version") == VERSION)

    if resume_run is None:
        candidates = [
            p.parent
            for p in output_root.glob("*/config.json")
            if compatible(json.loads(p.read_text()))
        ]
        if candidates:
            resume_run = max(
                candidates, key=lambda p: len(list((p / "checkpoints").glob("*.json")))
            )
    base = resume_run or output_root / digest_json(identity)[:24]
    if resume_run is not None:
        previous = json.loads((base / "config.json").read_text())
        if not compatible(previous):
            raise ValueError("Existing run is not compatible with this model, policy and worker")
        identity = previous
    (base / "parts").mkdir(parents=True, exist_ok=True)
    (base / "checkpoints").mkdir(exist_ok=True)
    scratch_root.mkdir(parents=True, exist_ok=True)
    state_dir = scratch_root / f"state-{base.name}"
    state_dir.mkdir(exist_ok=True)
    _write(base / "config.json", identity)
    with (state_dir / "run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("This archive filter run is already running") from error
        _write(
            base / "executions" / f"worker-{time.time_ns()}.json",
            {
                "pid": os.getpid(),
                "identity": execution_identity,
                "started_at": datetime.now(UTC).isoformat(),
                "resumed_run": str(base),
            },
        )
        _write(
            base / "status.json",
            {
                "stage": "resuming",
                "complete": False,
                "worker_pid": os.getpid(),
                "current_worker_sha256": execution_identity["worker_sha256"],
                "current_worker_version": VERSION,
                "run_dir": str(base),
                "completed_files": len(list((base / "checkpoints").glob("*.json"))),
                "total_files": len(plan["files"]),
                "cutoff": policy["cutoff"],
            },
        )
        with sqlite3.connect(state_dir / "scratch.sqlite") as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("PRAGMA cache_size=-32768")
            db.execute(
                "CREATE TABLE IF NOT EXISTS scores "
                "(input_sha TEXT PRIMARY KEY, score REAL NOT NULL)"
            )
            _body_tables(db)
            done = []
            new = 0
            for index, entry in enumerate(plan["files"], 1):
                file_id = digest_json([entry["path"], entry["sha256"]])
                part = base / "parts" / f"{file_id}.jsonl.gz"
                checkpoint = base / "checkpoints" / f"{file_id}.json"
                if checkpoint.exists():
                    saved = json.loads(checkpoint.read_text())
                    if saved["input"] != entry or sha256_file(part) != saved["output_sha256"]:
                        raise ValueError("Completed source checkpoint is corrupt")
                    done.append(saved)
                    _seed_bodies(db, part, file_id, index, saved["output_sha256"])
                    print(f"Reused source {index}/{len(plan['files'])}", flush=True)
                    continue
                if max_files is not None and new >= max_files:
                    break
                status = {
                    "worker_pid": os.getpid(),
                    "current_worker_sha256": execution_identity["worker_sha256"],
                    "stage": "scoring",
                    "complete": False,
                    "run_dir": str(base),
                    "completed_files": len(done),
                    "total_files": len(plan["files"]),
                    "current_file": entry["path"],
                    "cutoff": policy["cutoff"],
                }
                _write(base / "status.json", status)
                print(f"Archive file {index}/{len(plan['files'])}: {entry['path']}", flush=True)
                if shutil.disk_usage(scratch_root).free < entry["bytes"] * 3 + 500_000_000:
                    raise ValueError(
                        "Insufficient scratch disk for the next source file; "
                        "completed files are saved"
                    )
                with tempfile.TemporaryDirectory(prefix="tech-filter-", dir=scratch_root) as temp:
                    source = Path(temp) / "source.parquet"
                    if source_mode == "origin":
                        _download(entry, plan, source)
                    else:
                        assert drive_root is not None
                        source = drive_root / "raw" / plan["revision"] / entry["path"]
                    if (
                        source.stat().st_size != entry["bytes"]
                        or sha256_file(source) != entry["sha256"]
                    ):
                        raise ValueError("Raw source checksum mismatch")
                    temporary = part.with_suffix(".partial")
                    result = _score_part(
                        source,
                        temporary,
                        entry,
                        plan,
                        bundle,
                        db,
                        policy["cutoff"],
                        batch_size=batch_size,
                        start=date(2025, 1, 1),
                        end=date.fromisoformat(identity["end_exclusive"]),
                        uncertain_inputs=set(policy.get("uncertain_input_sha256", [])),
                        policy_id=policy["policy_id"],
                        model_sha=model["model_sha256"],
                        source_index=index,
                        file_id=file_id,
                    )
                    temporary.replace(part)
                    saved = {
                        "input": entry,
                        "output_sha256": sha256_file(part),
                        "worker_sha256": execution_identity["worker_sha256"],
                        "worker_version": VERSION,
                        **result,
                    }
                    _write(checkpoint, saved)
                    for body in db.execute("SELECT * FROM body_pending"):
                        _remember_body(db, "body_refs", body)
                    db.execute(
                        "INSERT OR REPLACE INTO body_files VALUES (?,?)",
                        (file_id, saved["output_sha256"]),
                    )
                    db.commit()
                    done.append(saved)
                    new += 1
                print(
                    f"Saved file {len(done)}/{len(plan['files'])}: {result['counts']}", flush=True
                )
            totals: Counter[str] = Counter()
            for saved in done:
                totals.update(saved["counts"])
            status = {
                "worker_pid": os.getpid(),
                "current_worker_sha256": execution_identity["worker_sha256"],
                "stage": "scoring",
                "complete": False,
                "run_dir": str(base),
                "completed_files": len(done),
                "total_files": len(plan["files"]),
                "cutoff": policy["cutoff"],
                "event_row_counts": dict(totals),
                "source_as_of": plan["active_as_of"],
                "identity": identity,
            }
            if len(done) == len(plan["files"]):
                _write(base / "status.json", {**status, "stage": "consolidating"})
                result = _consolidate(base, plan["files"], db)
                status.update(
                    stage="complete",
                    complete=True,
                    consolidation=result,
                    completed_at=datetime.now(UTC).isoformat(),
                )
            _write(base / "status.json", status)
            return status


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--drive-root", type=Path)
    parser.add_argument("--source-mode", choices=("drive", "origin"), default="origin")
    parser.add_argument("--max-files", type=int)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--resume-run", type=Path)
    args = parser.parse_args()
    try:
        result = run_archive(
            args.model_dir,
            args.policy,
            args.plan,
            args.output_root,
            args.scratch_root,
            drive_root=args.drive_root,
            source_mode=args.source_mode,
            max_files=args.max_files,
            batch_size=args.batch_size,
            resume_run=args.resume_run,
        )
    except (Exception, KeyboardInterrupt) as error:
        for path in args.output_root.glob("*/status.json"):
            status = json.loads(path.read_text())
            if status.get("worker_pid") == os.getpid():
                status.update(
                    stage="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                    error_type=type(error).__name__,
                    complete=False,
                    resume="Rerun the same command; completed source files are checkpointed.",
                )
                _write(path, status)
        raise
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
