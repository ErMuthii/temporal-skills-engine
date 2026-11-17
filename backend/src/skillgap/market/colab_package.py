"""Build a small allowlisted runtime ZIP and a matching output-free Colab notebook."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import digest_json

UV_VERSION = "0.12.15"


def notebook(zip_name: str, zip_sha256: str, bundle_id: str) -> dict[str, Any]:
    cells: list[dict[str, Any]] = []

    def add(kind: str, source: str) -> None:
        value: dict[str, Any] = {
            "cell_type": kind,
            "metadata": {},
            "source": source.strip() + "\n",
            "id": digest_json([len(cells), kind, source])[:12],
        }
        if kind == "code":
            value.update(execution_count=None, outputs=[])
        cells.append(value)

    add(
        "markdown",
        """
# Temporal Skills Engine — OpenJobData cloud setup

Use **Runtime → Change runtime type → CPU**. This notebook uses your Google Drive
for persistent files and Colab's temporary disk for processing. It does not mount
Drive on your Mac, connect to PostgreSQL, expose your local API, train a model, or
upload private email/CV data. Initial extraction is dictionary + alias normalization.

Run cells in order. First process **two files only**, inspect the outputs, then
explicitly enable larger chunks. Rerun setup cells after a runtime reset: completed
file checkpoints are reused. Run only one notebook writer for this project folder.

The full pinned inventory contains repeated events, not just unique jobs. Exported
event shards require global lifecycle/version deduplication before market statistics.
Technical eligibility is the current conservative title classifier, not a guarantee
of finding every technical role. Missing text/dates are reported; zero-skill jobs stay.

Mounting Drive gives notebook code access to your Drive. Use only this notebook
and the checksum-matched runtime archive. Do not paste API keys into its cells.
""",
    )
    add(
        "code",
        """
from google.colab import drive
drive.mount('/content/drive')
""",
    )
    add(
        "code",
        f"""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile

DRIVE_ROOT = Path('/content/drive/MyDrive/TemporalSkillsEngine/OpenJobData')
SCRATCH_ROOT = Path('/content/openjob-scratch')
BUNDLE_ID = {bundle_id!r}
ZIP_NAME = {zip_name!r}
EXPECTED_ZIP_SHA256 = {zip_sha256!r}
DRIVE_BUNDLE = DRIVE_ROOT / 'runtime' / BUNDLE_ID / ZIP_NAME
RUNTIME_ROOT = Path('/content/temporal-runtime') / BUNDLE_ID

def file_hash(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()

DRIVE_ROOT.mkdir(parents=True, exist_ok=True)
if DRIVE_BUNDLE.exists():
    archive_path = DRIVE_BUNDLE
    print('Using the saved runtime archive.')
else:
    from google.colab import files
    print('Upload ONLY this runtime archive:', ZIP_NAME)
    uploaded = files.upload()
    if set(uploaded) != {{ZIP_NAME}}:
        raise ValueError('Upload only the matching runtime ZIP. No .env, emails or data archives.')
    archive_path = Path('/content') / ZIP_NAME
    archive_path.write_bytes(uploaded[ZIP_NAME])

if file_hash(archive_path) != EXPECTED_ZIP_SHA256:
    raise ValueError('Runtime ZIP checksum mismatch; do not execute it.')
if not DRIVE_BUNDLE.exists():
    DRIVE_BUNDLE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(archive_path, DRIVE_BUNDLE)
    if file_hash(DRIVE_BUNDLE) != EXPECTED_ZIP_SHA256:
        raise ValueError('Drive archive readback failed.')

RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(archive_path) as archive:
    metadata = json.loads(archive.read('bundle-manifest.json'))
    allowed = set(metadata['files']) | {{'bundle-manifest.json'}}
    if set(archive.namelist()) != allowed:
        raise ValueError('Unexpected files in runtime archive.')
    if sum(item.file_size for item in archive.infolist()) > 20_000_000:
        raise ValueError('Runtime archive is unexpectedly large.')
    for name, expected in metadata['files'].items():
        target = (RUNTIME_ROOT / name).resolve()
        if not target.is_relative_to(RUNTIME_ROOT.resolve()):
            raise ValueError('Unsafe archive path.')
        content = archive.read(name)
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError('Source-file checksum mismatch.')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

BACKEND = RUNTIME_ROOT / 'backend'
print('Runtime verified. Persistent project folder:', DRIVE_ROOT)
""",
    )
    add(
        "markdown",
        """
## Install the locked Python environment

The worker runs in its own Python 3.12 environment regardless of Colab's notebook
kernel version. The lockfile and current source are in the ZIP; a GitHub commit
is not required. This downloads runtime dependencies, not the entire dataset.
""",
    )
    add(
        "code",
        f"""
subprocess.run([sys.executable, '-m', 'pip', 'install', '--quiet', 'uv=={UV_VERSION}'], check=True)
UV = shutil.which('uv')
if UV is None:
    raise RuntimeError('uv installation is unavailable.')
subprocess.run([UV, 'sync', '--project', str(BACKEND), '--locked',
                '--extra', 'global-data', '--python', '3.12'], check=True)
WORKER_PYTHON = BACKEND / '.venv/bin/python'

def run_worker(arguments, capture=False):
    command = [str(WORKER_PYTHON), '-m', 'skillgap.market.cloud_cli', *arguments]
    return subprocess.run(command, cwd=BACKEND, check=True, text=True, capture_output=capture)

print('Locked worker environment installed. GPU is not needed for this baseline.')
""",
    )
    add(
        "markdown",
        """
## Prepare and inspect the acquisition plan

This step fetches only metadata. The plan includes **all full current shards and
all full historical change/closure files** at the frozen revision, with checksums.
It excludes minimal duplicates and optional companies. Expect about 52.0 GB in
438 source files; the 60 GB source budget is explicit. Check Drive's available
quota in your browser; the mounted filesystem is not a reliable quota display.
""",
    )
    add(
        "code",
        """
prepared = run_worker(['plan', '--drive-root', str(DRIVE_ROOT)], capture=True)
PLAN_SUMMARY = json.loads(prepared.stdout)
PLAN_PATH = Path(PLAN_SUMMARY['plan_path'])
print(json.dumps(PLAN_SUMMARY, indent=2))
if PLAN_SUMMARY['total_bytes'] > 60_000_000_000:
    raise ValueError('Source acquisition exceeds the explicit 60 GB budget.')
""",
    )
    add(
        "markdown",
        """
## Smoke test — two files

This is a real, bounded download + archive + technical filtering + skill
extraction/normalization run. It does not acquire all 438 files. The worker removes
only its own temporary scratch directory after each successful file; raw copies
and outputs remain on Drive. Network/schema/Drive failures stop the run. Rerun
the cell to resume; existing committed checkpoints are checked, not overwritten.
""",
    )
    add(
        "code",
        """
run_worker(['run', '--drive-root', str(DRIVE_ROOT), '--scratch-root', str(SCRATCH_ROOT),
            '--plan', str(PLAN_PATH), '--max-files', '2', '--max-run-bytes', '2000000000'])
""",
    )
    add(
        "code",
        """
import gzip
from collections import Counter

run_folders = sorted((DRIVE_ROOT / 'runs').iterdir())
for folder in run_folders:
    checkpoint_files = sorted((folder / 'checkpoints').glob('*.json'))
    totals = Counter()
    for path in checkpoint_files:
        checkpoint = json.loads(path.read_text())
        totals.update(checkpoint['counts'])
    print(folder.name, 'committed files:', len(checkpoint_files), 'event counts:', dict(totals))

    # Show IDs/spans only. Real descriptions never enter the shared notebook outputs.
    event_files = sorted((folder / 'events').glob('*.jsonl.gz'))
    if event_files:
        with gzip.open(event_files[0], 'rt', encoding='utf-8') as handle:
            first = next((json.loads(line) for line in handle if line.strip()), None)
        if first:
            print('Sample role:', first['posting']['role_family'])
            print('Mapped skill examples:', [(m['surface'], m['skill_id'])
                  for m in first['extraction']['mentions'][:10]])
""",
    )
    add(
        "markdown",
        """
## Continue the full acquisition in restartable chunks

After the smoke test works, change `CONTINUE_FULL_ACQUISITION` below to `True`.
This bounded cell invocation processes at most 20 additional files/15 GB of source input.
Keep the notebook interactive; do not use keep-alive tricks or unattended remote
control. Rerun this cell, or repeat setup after a runtime reset, until the worker
reports `complete: true`. No paid inference API, GPU or fine-tuning is used.

Completed outputs are compressed **event shards**, not a final deduplicated corpus.
Do not import these directly into market tables or calculate skill percentages
by adding event rows. Global lifecycle/version consolidation, country validation,
bounded corpus export and an independent extraction evaluation remain separate steps.
""",
    )
    add(
        "code",
        """
CONTINUE_FULL_ACQUISITION = False
if CONTINUE_FULL_ACQUISITION:
    run_worker(['run', '--drive-root', str(DRIVE_ROOT), '--scratch-root', str(SCRATCH_ROOT),
                '--plan', str(PLAN_PATH), '--max-files', '20', '--max-run-bytes', '15000000000'])
else:
    print('Full acquisition is not enabled. Inspect the two-file smoke test first.')
""",
    )
    add(
        "markdown",
        """
## Resume all remaining planned files

After the smoke test and at least one bounded chunk succeeded, this optional
single invocation can resume the **same pinned 438-file inventory**. It is capped
at 60 GB of source input; the plan itself is about 52 GB. The worker verifies
each committed checkpoint, archives each input by checksum, and checkpoints
each derived output separately. A Colab runtime limit or interruption may stop
the invocation; rerun this cell after reconnecting to continue. Do not run this
while another acquisition cell or process is still active.
""",
    )
    add(
        "code",
        """
RESUME_REMAINING_INVENTORY = False
if RESUME_REMAINING_INVENTORY:
    run_worker(['run', '--drive-root', str(DRIVE_ROOT), '--scratch-root', str(SCRATCH_ROOT),
                '--plan', str(PLAN_PATH), '--max-files', '438',
                '--max-run-bytes', '60000000000'])
else:
    print('Set RESUME_REMAINING_INVENTORY to True only after successful bounded chunks.')
""",
    )
    add(
        "markdown",
        """
## Freeze a complete posting cohort

Run this **only after acquisition reports `complete: true`**. The command refuses
an incomplete inventory by default. It consolidates repeated update/snapshot/
closure events into observed posting lifecycles, retains original descriptions
and exact extraction spans, and quarantines ambiguous supplier geography as
Unknown. The chosen end date is exclusive, so this example includes the four
complete posting months June–September 2026; October is incomplete.
""",
    )
    add(
        "code",
        """
FREEZE_COMPLETE_CORPUS = False
if FREEZE_COMPLETE_CORPUS:
    frozen = run_worker([
        'consolidate', '--drive-root', str(DRIVE_ROOT),
        '--scratch-root', str(SCRATCH_ROOT), '--plan', str(PLAN_PATH),
        '--start', '2026-06-01', '--end', '2026-10-01',
    ], capture=True)
    CORPUS_SUMMARY = json.loads(frozen.stdout)
    if not CORPUS_SUMMARY['source_complete']:
        raise RuntimeError('Refusing a partial corpus for market analysis.')
    CORPUS_PATH = Path(CORPUS_SUMMARY['corpus_path'])
    print(json.dumps(CORPUS_SUMMARY, indent=2))
else:
    print('Full-corpus consolidation is disabled until every source file is committed.')
""",
    )
    add(
        "markdown",
        """
## Freeze an independent review sample

The held-out sample contains source descriptions and the current extractor's
predictions, plus a **blank** human-review template. Predictions are not gold
labels. Have a reviewer mark technical eligibility and every explicitly named
technology/tool/methodology span, including omissions, without using these
records to tune the extractor. Keep the completed review JSONL in the sample
folder. Extraction metrics must be checked before presenting skill percentages.
""",
    )
    add(
        "code",
        """
CREATE_HELDOUT_SAMPLE = False
if CREATE_HELDOUT_SAMPLE:
    if 'CORPUS_PATH' not in globals():
        raise RuntimeError('Freeze a complete corpus first.')
    sampled = run_worker([
        'sample', '--drive-root', str(DRIVE_ROOT),
        '--corpus', str(CORPUS_PATH), '--sample-count', '48',
    ], capture=True)
    SAMPLE_SUMMARY = json.loads(sampled.stdout)
    if not SAMPLE_SUMMARY['source_complete']:
        raise RuntimeError('Refusing a partial-corpus review as the final evaluation.')
    SAMPLE_DIR = Path(SAMPLE_SUMMARY['sample_path']).parent
    print(json.dumps(SAMPLE_SUMMARY, indent=2))
else:
    print('Create the held-out sample after the complete corpus is frozen.')
""",
    )
    add(
        "code",
        """
SCORE_COMPLETED_REVIEW = False
if SCORE_COMPLETED_REVIEW:
    if 'SAMPLE_DIR' not in globals():
        raise RuntimeError('Create the held-out sample first.')
    REVIEW_FILE = SAMPLE_DIR / 'completed-review.jsonl'
    if not REVIEW_FILE.exists():
        raise FileNotFoundError('Put independently reviewed labels at ' + str(REVIEW_FILE))
    scored = run_worker([
        'evaluate', '--drive-root', str(DRIVE_ROOT),
        '--sample-dir', str(SAMPLE_DIR), '--review-file', str(REVIEW_FILE),
    ], capture=True)
    print(scored.stdout)
else:
    print('The review template is not an evaluation; score only completed human labels.')
""",
    )
    add(
        "markdown",
        """
## Finish a session safely

Use this cell after a batch has stopped running. It flushes pending Drive writes
and unmounts Drive **from Colab only**. Verify the project files in Drive's web UI.
If you continue in the same session, rerun the mount cell first. Do not disconnect
while a file is being processed. Free Colab sessions can terminate; checkpoints
let the next session continue without assuming interrupted files were completed.
""",
    )
    add(
        "code",
        """
drive.flush_and_unmount(timeout_ms=60000)
print('Drive flushed and unmounted from Colab. Your Mac mount was not changed.')
""",
    )
    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "cells": cells,
        "metadata": {
            "colab": {"name": "OpenJobData cloud setup.ipynb"},
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.12"},
        },
    }


def build_package(repository: Path, output_root: Path) -> dict[str, Any]:
    repository = repository.resolve()
    paths = [
        repository / "backend/pyproject.toml",
        repository / "backend/uv.lock",
        repository / "backend/src/skillgap/annotation/skill_taxonomy.json",
    ]
    paths.extend(
        sorted(
            path
            for path in (repository / "backend/src").rglob("*")
            if path.is_file() and path.suffix == ".py" and "__pycache__" not in path.parts
        )
    )
    checksums = {str(path.relative_to(repository)): sha256_file(path) for path in paths}
    if not checksums or any(
        ".env" in name or not name.startswith("backend/") for name in checksums
    ):
        raise ValueError("Unexpected runtime allowlist")
    bundle_id = digest_json(checksums)
    folder = output_root / bundle_id
    folder.mkdir(parents=True, exist_ok=True)
    name = f"temporal-colab-runtime-{bundle_id[:12]}.zip"
    archive = folder / name
    if not archive.exists():
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for path in paths:
                info = zipfile.ZipInfo(
                    str(path.relative_to(repository)), date_time=(2020, 1, 1, 0, 0, 0)
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                bundle.writestr(info, path.read_bytes())
            bundle.writestr(
                zipfile.ZipInfo("bundle-manifest.json", date_time=(2020, 1, 1, 0, 0, 0)),
                json.dumps({"bundle_id": bundle_id, "files": checksums}, sort_keys=True),
            )
    with zipfile.ZipFile(archive) as bundle:
        metadata = json.loads(bundle.read("bundle-manifest.json"))
        if metadata != {"bundle_id": bundle_id, "files": checksums} or set(
            bundle.namelist()
        ) != set(checksums) | {"bundle-manifest.json"}:
            raise ValueError("Existing runtime bundle differs")
        for entry, expected in checksums.items():
            if hashlib.sha256(bundle.read(entry)).hexdigest() != expected:
                raise ValueError("Runtime source checksum mismatch")
    notebook_path = folder / "openjobdata_colab.ipynb"
    content = json.dumps(notebook(name, sha256_file(archive), bundle_id), indent=2) + "\n"
    if notebook_path.exists() and notebook_path.read_text() != content:
        raise ValueError("Existing generated notebook differs; rebuild in a new output directory")
    if not notebook_path.exists():
        notebook_path.write_text(content)
    return {
        "bundle_id": bundle_id,
        "runtime_zip": str(archive),
        "notebook": str(notebook_path),
        "runtime_zip_sha256": sha256_file(archive),
        "runtime_zip_bytes": archive.stat().st_size,
        "source_files": len(checksums),
        "contains_private_data": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=Path(__file__).resolve().parents[4])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or args.repository / "data/processed/colab_setup"
    print(json.dumps(build_package(args.repository, output), indent=2))


if __name__ == "__main__":
    main()
