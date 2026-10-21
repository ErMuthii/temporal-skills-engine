"""Package one extractor dataset for a Colab GPU run, with a matching training notebook.

The ZIP holds Python source, the training windows and (optionally) the development sample so the
notebook can train, plot the loss curves and score the model against human gold labels in one place.
It contains posting text, so it is written under ignored `data/processed/` and belongs on private
Drive only. It never contains `.env`, the corpus, the test sample or model weights.
"""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from skillgap.market.corpus import digest_json

SOURCE_ROOT = Path(__file__).resolve().parents[2]
DATASET_FILES = ("manifest.json", "train.jsonl", "validation.jsonl")
SAMPLE_FILES = ("manifest.json", "sample.jsonl", "human-reviews.jsonl")
OPTIONAL_SAMPLE_FILE = "scope-audit.json"
MAX_BUNDLE_BYTES = 60_000_000


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def collect_files(
    dataset_dir: Path, sample_dir: Path | None, source_root: Path = SOURCE_ROOT
) -> dict[str, bytes]:
    """Allowlisted files only: package source, one dataset, and one optional development sample."""
    files: dict[str, bytes] = {
        "backend/pyproject.toml": (source_root.parent / "pyproject.toml").read_bytes(),
    }
    package = source_root / "skillgap"
    for path in sorted(package.rglob("*")):
        if path.is_file() and path.suffix in {".py", ".json"} and "__pycache__" not in path.parts:
            relative = path.relative_to(package).as_posix()
            files[f"backend/src/skillgap/{relative}"] = path.read_bytes()
    for name in DATASET_FILES:
        files[f"dataset/{name}"] = (dataset_dir / name).read_bytes()
    if sample_dir is not None:
        for name in SAMPLE_FILES:
            path = sample_dir / name
            if not path.exists():
                raise ValueError(f"{path} is missing; the development sample must be reviewed")
            files[f"dev_sample/{name}"] = path.read_bytes()
        optional = sample_dir / OPTIONAL_SAMPLE_FILE
        if optional.exists():
            files[f"dev_sample/{OPTIONAL_SAMPLE_FILE}"] = optional.read_bytes()
    return files


def write_zip(files: dict[str, bytes], path: Path) -> str:
    """A deterministic archive (fixed timestamps) so the same inputs give the same checksum."""
    manifest = {"files": {name: _sha256(content) for name, content in files.items()}}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in [*files.items(),
                              ("bundle-manifest.json", json.dumps(manifest).encode())]:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, content)
    return _sha256(path.read_bytes())


def notebook(
    zip_name: str, zip_sha256: str, dataset_id: str, *, has_sample: bool
) -> dict[str, Any]:
    cells: list[dict[str, Any]] = []

    def add(kind: str, source: str) -> None:
        cell: dict[str, Any] = {
            "cell_type": kind, "metadata": {}, "source": source.strip() + "\n",
            "id": digest_json([len(cells), kind, source])[:12],
        }
        if kind == "code":
            cell.update(execution_count=None, outputs=[])
        cells.append(cell)

    add("markdown", f"""
# Fine-tuning a skill-span extractor (GLiNER)

**What this notebook does.** It fine-tunes the small GLiNER model to mark technical-skill spans in
job-posting text, plots how training went, and scores the result against **human gold labels** next
to the project's dictionary extractor.

**What the training data is.** Silver labels: 300 postings labelled by language models (Groq
`openai/gpt-oss-120b` and a chat model) and aligned to the exact text. They are *unverified*, so the
validation loss below only shows the model learning to imitate those labels. It is **not** an
accuracy figure. Accuracy is the last section, measured on postings a person labelled, which were
excluded from training by posting key and by text hash.

Dataset `{dataset_id[:12]}`. Use a GPU: **Runtime → Change runtime type → T4 GPU**.
Run the cells in order.
""")
    add("markdown", "## 1. Check the GPU")
    add("code", """
import subprocess, sys
print(sys.version)
print(subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv'],
                     capture_output=True, text=True).stdout or 'NO GPU: training is far too slow')
""")
    add("markdown", f"""
## 2. Load the bundle

Upload `{zip_name}` to `My Drive/TemporalSkillsEngine/extractor/` first (private; it contains
posting text). The cell checks the archive checksum before unpacking it.
""")
    add("code", f"""
from google.colab import drive
drive.mount('/content/drive')

import hashlib, json, zipfile
from pathlib import Path

ZIP_PATH = Path('/content/drive/MyDrive/TemporalSkillsEngine/extractor/{zip_name}')
EXPECTED_SHA256 = {zip_sha256!r}
ROOT = Path('/content/extractor')

if hashlib.sha256(ZIP_PATH.read_bytes()).hexdigest() != EXPECTED_SHA256:
    raise ValueError('Bundle checksum mismatch; do not run it.')
with zipfile.ZipFile(ZIP_PATH) as archive:
    manifest = json.loads(archive.read('bundle-manifest.json'))
    if set(archive.namelist()) != set(manifest['files']) | {{'bundle-manifest.json'}}:
        raise ValueError('Unexpected files in the bundle.')
    for name, expected in manifest['files'].items():
        target = (ROOT / name).resolve()
        if not target.is_relative_to(ROOT.resolve()):
            raise ValueError('Unsafe path in the bundle.')
        content = archive.read(name)
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f'Checksum mismatch for {{name}}')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
data = json.loads((ROOT / 'dataset' / 'manifest.json').read_text())
print({{k: data[k] for k in data if k in ('dataset_id', 'counts', 'windows', 'spans', 'postings')}})
""")
    add("markdown", """
## 3. Install the training environment

The project needs Python 3.12, so this makes a separate 3.12 environment with `uv` and installs the
project itself with its `extractor-training` extra (GLiNER 0.2.24 and its pinned companions). It
takes a few minutes (PyTorch is large).
""")
    add("code", """
!pip -q install uv
!uv venv --python 3.12 /content/venv
!uv pip install --python /content/venv/bin/python "/content/extractor/backend[extractor-training]"
""")
    add("markdown", """
## 4. Train

Base model `urchade/gliner_small-v2.1` (pinned revision), one label (`technical skill`), 5 epochs.
Validation loss is computed throughout and saved to `history.json`.
""")
    add("code", """
import os, subprocess
OUT = Path('/content/out/extractor-v1')
env = {**os.environ, 'TOKENIZERS_PARALLELISM': 'false'}
run = subprocess.run(
    ['/content/venv/bin/python', '-m', 'skillgap.market.extractor_train',
     '--dataset-dir', str(ROOT / 'dataset'), '--output-dir', str(OUT),
     '--epochs', '5', '--batch-size', '8'],
    cwd=ROOT / 'backend', env=env, text=True)
assert run.returncode == 0, 'training failed; read the log above'
print(json.dumps(json.loads((OUT / 'training.json').read_text()), indent=2))
""")
    add("markdown", """
## 5. Training curves

Training loss falling shows the model is fitting the silver labels. Validation loss (a held-out
slice of the *same* silver labels) rising while training loss falls would mean overfitting.
""")
    add("code", """
import matplotlib.pyplot as plt
history = json.loads((OUT / 'history.json').read_text())
train = [(h['step'], h['loss']) for h in history if 'loss' in h]
valid = [(h['step'], h['eval_loss']) for h in history if 'eval_loss' in h]
fig, ax = plt.subplots(figsize=(7, 4))
ax.plot(*zip(*train), label='training loss', alpha=0.8)
if valid:
    ax.plot(*zip(*valid), label='validation loss (silver)', marker='o')
ax.set_xlabel('step'); ax.set_ylabel('loss'); ax.set_yscale('log'); ax.legend(); ax.grid(alpha=0.3)
ax.set_title('GLiNER fine-tuning on silver labels')
fig.tight_layout(); fig.savefig(OUT / 'training-curves.png', dpi=150); plt.show()
print('first/last training loss:', train[0][1], train[-1][1])
print('best validation loss:', min(v for _, v in valid) if valid else 'n/a')
""")
    if has_sample:
        add("markdown", """
## 6. Score against human gold labels

The same postings are scored three ways: the project's dictionary extractor, the **untuned** base
model, and the **fine-tuned** model at several confidence thresholds. Only postings a human marked
as technical roles are scored. Two ways of counting are reported:

- **span**: every mention is an item. Correct means the exact span (strict) or IoU ≥ 0.5 (lenient).
  A skill repeated five times and labelled once by the human counts as four false positives.
- **skill**: each distinct skill is one item per posting, which matches how the humans labelled and
  how the market statistics count (postings per skill). **Use this one for the headline.**

**Pick the threshold on this development sample only.** The untouched 200-posting test sample is
run once, afterwards, with the model and threshold already fixed. If the review is incomplete, the
output is marked *partial*; treat it as indicative, not as a result.
""")
        add("code", """
def evaluate(name, args):
    output = OUT / f'eval-{name}.json'
    run = subprocess.run(
        ['/content/venv/bin/python', '-m', 'skillgap.market.extractor_eval',
         '--sample-dir', str(ROOT / 'dev_sample'), '--allow-partial', '--output', str(output),
         '--thresholds', '0.3', '0.5', '0.7', *args],
        cwd=ROOT / 'backend', env=env, text=True, capture_output=True)
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(output.read_text())

base = evaluate('base', ['--dictionary', '--labels', 'project',
                         '--gliner', 'base=urchade/gliner_small-v2.1'])
tuned = evaluate('finetuned', ['--labels', 'single', '--gliner', f'finetuned={OUT / "final"}'])
results = {**{k: v for k, v in base.items() if isinstance(v, dict)},
           **{k: v for k, v in tuned.items() if isinstance(v, dict)}}
print('partial review:', base['partial'])
""")
        add("code", """
import pandas as pd
rows = []
for name, r in results.items():
    for kind, label in (('exact_span', 'span strict'), ('lenient_span_iou_0.5', 'span lenient'),
                        ('skill_exact', 'skill strict'),
                        ('skill_lenient_iou_0.5', 'skill lenient')):
        m = r[kind]
        rows.append({'extractor': name, 'match': label,
                     'precision': m['precision'], 'recall': m['recall'], 'f1': m['f1'],
                     'tp': m['tp'], 'fp': m['fp'], 'fn': m['fn'],
                     'postings': r['postings_scored'], 'gold skills': r['gold_skills']})
table = pd.DataFrame(rows).round(3)
table.to_csv(OUT / 'results-table.csv', index=False)
table
""")
    add("markdown", """
## 7. Save the outputs

The model, logs, curve and (if scored) results go to Drive. Model weights stay out of Git;
download them to `models/artifacts/` on your Mac.
""")
    add("code", """
import shutil
RESULTS = Path('/content/drive/MyDrive/TemporalSkillsEngine/extractor/results')
DEST = RESULTS / data['dataset_id'][:12]
if DEST.exists():
    raise ValueError(f'{DEST} already exists; refusing to overwrite a previous run.')
shutil.copytree(OUT, DEST, ignore=shutil.ignore_patterns('checkpoints'))
print('saved to', DEST)
""")
    return {
        "cells": cells,
        "metadata": {
            "accelerator": "GPU",
            "colab": {"provenance": []},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
        },
        "nbformat": 4, "nbformat_minor": 5,
    }


def build_bundle(dataset_dir: Path, sample_dir: Path | None, output_root: Path) -> dict[str, Any]:
    manifest = json.loads((dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    dataset_id = manifest["dataset_id"]
    files = collect_files(dataset_dir, sample_dir)
    if sum(len(content) for content in files.values()) > MAX_BUNDLE_BYTES:
        raise ValueError("The bundle is unexpectedly large; check what was included")
    target = output_root / dataset_id[:12]
    target.mkdir(parents=True, exist_ok=True)
    zip_name = f"extractor_bundle_{dataset_id[:12]}.zip"
    digest = write_zip(files, target / zip_name)
    notebook_path = target / f"extractor_training_{dataset_id[:12]}.ipynb"
    notebook_path.write_text(json.dumps(
        notebook(zip_name, digest, dataset_id, has_sample=sample_dir is not None), indent=1
    ) + "\n", encoding="utf-8")
    return {
        "dataset_id": dataset_id, "zip": str(target / zip_name), "zip_sha256": digest,
        "notebook": str(notebook_path), "includes_dev_sample": sample_dir is not None,
        "files": len(files),
        "next": "Upload the ZIP to My Drive/TemporalSkillsEngine/extractor/, then open the "
                "notebook in Colab.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--dev-sample-dir", type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = build_bundle(args.dataset_dir, args.dev_sample_dir, args.output_root)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
