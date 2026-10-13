"""Pinned, checksum-verified acquisition with an explicit sampled-file plan."""

import json
import re
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import OPENJOB_REPO, OPENJOB_REVISION, digest_json
from skillgap.market.sources import download

PLAN_VERSION = "openjob-acquisition-v1"


def safe_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not value.startswith("data/"):
        raise ValueError("Unsafe OpenJobData repository path")
    return value


def repository_url(path: str, revision: str = OPENJOB_REVISION) -> str:
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("An immutable repository commit is required")
    return f"https://huggingface.co/datasets/{OPENJOB_REPO}/resolve/{revision}/{safe_path(path)}"


def prepare_plan(root: Path, *, dates: list[date] | None = None) -> Path:
    cache = root / "raw/global/openjobdata" / OPENJOB_REVISION
    metadata_path = cache / "metadata-blobs.json"
    manifest_path = cache / "data/manifests/current.json"
    download(
        f"https://huggingface.co/api/datasets/{OPENJOB_REPO}/revision/"
        f"{OPENJOB_REVISION}?blobs=true",
        metadata_path,
        10_000_000,
    )
    download(repository_url("data/manifests/current.json"), manifest_path, 2_000_000)
    metadata = json.loads(metadata_path.read_text())
    manifest = json.loads(manifest_path.read_text())
    plan = build_plan(metadata, manifest, dates=dates)
    plan["metadata_sha256"] = sha256_file(metadata_path)
    plan["current_manifest_sha256"] = sha256_file(manifest_path)
    plan["plan_id"] = digest_json(plan)
    target = root / "processed/openjob_audit" / f"plan-{plan['plan_id']}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_text(json.dumps(plan, indent=2) + "\n")
    return target


def build_plan(
    metadata: dict[str, Any], manifest: dict[str, Any], *, dates: list[date] | None = None
) -> dict[str, Any]:
    if metadata.get("sha") != OPENJOB_REVISION:
        raise ValueError("Metadata revision mismatch")
    inventory = {row["rfilename"]: row for row in metadata["siblings"]}
    changes: dict[str, list[str]] = defaultdict(list)
    for path in inventory:
        if path.startswith("data/changes/full/") and path.endswith(".parquet"):
            match = re.search(r"/date=(\d{4}-\d{2}-\d{2})/", path)
            if match:
                changes[match[1]].append(path)
    if not changes:
        raise ValueError("No dated full change files found")
    if dates:
        selected_dates = sorted({day.isoformat() for day in dates})
        if any(day not in changes for day in selected_dates):
            raise ValueError("A requested audit date is absent from the pinned inventory")
    else:
        months: dict[str, list[str]] = defaultdict(list)
        for day in sorted(changes):
            months[day[:7]].append(day)
        selected_dates = []
        for month, days in sorted(months.items()):
            # Spread the bounded audit across months. July reuses the existing audit day.
            target = 1 if month == "2026-07" else 15
            selected_dates.append(min(days, key=lambda day: abs(int(day[-2:]) - target)))
        if len(selected_dates) > 12:
            raise ValueError("Specify at most twelve audit dates for a bounded plan")
    files: list[dict[str, Any]] = []

    def add(path: str, *, kind: str, selected: int, available: int, day: str | None) -> None:
        safe_path(path)
        info = inventory.get(path)
        if info is None:
            raise ValueError("Manifest or paired path absent from pinned inventory")
        sha = info.get("lfs", {}).get("sha256")
        size = info.get("size")
        if not re.fullmatch(r"[a-f0-9]{64}", str(sha)) or not isinstance(size, int):
            raise ValueError("Pinned file lacks a SHA256 or byte size")
        files.append(
            {
                "path": path,
                "sha256": sha,
                "bytes": size,
                "kind": kind,
                "variant": "full" if "/full/" in path else "minimal",
                "partition_date": day,
                "selected_full_files": selected,
                "available_full_files": available,
            }
        )

    for day in selected_dates:
        for kind in ("changes", "closed"):
            if kind == "closed" and day not in {selected_dates[0], selected_dates[-1]}:
                continue
            paths = sorted(
                path
                for path in inventory
                if path.startswith(f"data/{kind}/full/date={day}/") and path.endswith(".parquet")
            )
            if not paths:
                continue
            # Deterministic spread; never imply the first part is the whole day's data.
            chosen = min(paths, key=digest_json)
            for path in (chosen, chosen.replace(f"/{kind}/full/", f"/{kind}/minimal/")):
                add(path, kind=kind, selected=1, available=len(paths), day=day)
    shards = manifest["active"]["full"]["shards"]
    chosen_shard = min(shards, key=lambda key: digest_json(["audit", key]))
    for variant in ("full", "minimal"):
        entry = manifest["active"][variant]["shards"][chosen_shard]
        add(entry["path"], kind="active", selected=1, available=len(shards), day=None)
        if files[-1]["sha256"] != entry["sha256"] or files[-1]["bytes"] != entry["bytes"]:
            raise ValueError("Active manifest disagrees with repository file metadata")
    return {
        "version": PLAN_VERSION,
        "repository": OPENJOB_REPO,
        "revision": OPENJOB_REVISION,
        "active_as_of": manifest["active"]["as_of"],
        "dates": selected_dates,
        "files": files,
        "total_bytes": sum(row["bytes"] for row in files),
        "scope": "coverage audit and pilot only; selected dates and shards, not a census",
        "sampling": "one deterministic file per selected date/kind; "
        "one active shard; paired variants",
        "inventory_change_dates": len(changes),
        "inventory_first_date": min(changes),
        "inventory_last_date": max(changes),
    }


def load_plan(path: Path) -> dict[str, Any]:
    plan: dict[str, Any] = json.loads(path.read_text())
    if plan.get("version") != PLAN_VERSION or plan.get("repository") != OPENJOB_REPO:
        raise ValueError("Unsupported acquisition plan")
    identity = {key: value for key, value in plan.items() if key != "plan_id"}
    if digest_json(identity) != plan.get("plan_id") or plan["revision"] != OPENJOB_REVISION:
        raise ValueError("Acquisition plan identity mismatch")
    for entry in plan["files"]:
        safe_path(entry["path"])
    return plan


def file_path(root: Path, plan: dict[str, Any], entry: dict[str, Any]) -> Path:
    return root / "raw/global/openjobdata" / str(plan["revision"]) / safe_path(entry["path"])


def fetch_plan(
    root: Path,
    plan_path: Path,
    *,
    max_bytes: int = 1_200_000_000,
    max_file_bytes: int = 250_000_000,
) -> dict[str, Any]:
    plan = load_plan(plan_path)
    if not 0 < max_bytes <= 5_000_000_000 or not 0 < max_file_bytes <= 500_000_000:
        raise ValueError(
            "Download bounds must be positive and at most 5 GB total / 500 MB per file"
        )
    if plan["total_bytes"] > max_bytes or any(
        row["bytes"] > max_file_bytes for row in plan["files"]
    ):
        raise ValueError(
            "Plan exceeds download bounds; choose fewer dates or raise an explicit cap"
        )
    downloaded = reused = 0
    for index, entry in enumerate(plan["files"], 1):
        target = file_path(root, plan, entry)
        # Reuse the original public July audit without a second network transfer.
        old = (
            root
            / "raw/global/openjobdata"
            / (
                "legacy-full-2026-07-01.parquet"
                if entry["variant"] == "full"
                else "legacy-2026-07-01.parquet"
            )
        )
        if (
            not target.exists()
            and entry["path"].endswith("date=2026-07-01/2026-07-01.parquet")
            and entry["kind"] == "changes"
            and old.exists()
            and sha256_file(old) == entry["sha256"]
        ):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(old, target)
        existed = target.exists()
        print(f"OpenJobData file {index}/{len(plan['files'])}: {entry['path']}", flush=True)
        download(repository_url(entry["path"], plan["revision"]), target, max_file_bytes)
        if target.stat().st_size != entry["bytes"] or sha256_file(target) != entry["sha256"]:
            raise ValueError(f"Pinned file checksum/size mismatch: {entry['path']}")
        reused += int(existed)
        downloaded += 0 if existed else entry["bytes"]
    return {
        "plan_id": plan["plan_id"],
        "files": len(plan["files"]),
        "reused_files": reused,
        "downloaded_bytes": downloaded,
        "total_bytes": plan["total_bytes"],
    }
