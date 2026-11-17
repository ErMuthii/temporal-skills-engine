"""Build a rendered classifier notebook and a whitelisted CPU runtime ZIP."""

import argparse
import ast
import base64
import json
import shutil
import zipfile
from pathlib import Path


def build(root: Path, analysis: Path, plan: Path) -> Path:
    analysis = analysis.resolve()
    report = json.loads((analysis / "report.json").read_text())
    policy = json.loads((analysis / "policy.json").read_text())
    model_rel = "models/artifacts/eligibility_filter/93d4882877d2a844b0d6e05e"
    sample_rel = "data/processed/eligibility_training/62579034eb9a71bbae14dcf5"
    analysis_rel = analysis.relative_to(root).as_posix()
    cells = []

    def markdown(text):
        cells.append({"cell_type": "markdown", "metadata": {}, "source": text.splitlines(True)})

    def code(text, outputs=None):
        ast.parse(text)
        cells.append({"cell_type": "code", "execution_count": None, "metadata": {},
                      "source": text.splitlines(True), "outputs": outputs or []})

    markdown("""# Broad tech eligibility classifier: cutoff and archive filtering

TF-IDF title words/characters + description words → balanced logistic regression →
recall-oriented retention → lifecycle/text consolidation → LLM eligibility/extraction.

**Scope:** cloud/platform, DevOps/SRE, UX/UI engineering/design/research, software,
data/AI, security, IT support, embedded/hardware, enterprise and other digital roles.

The figures below come from the completed 5,000-record LLM-labelled sample.
Metrics use grouped out-of-fold predictions: each fold refits its own vectorizers
and classifier, keeping identical prepared descriptions in one fold. The cutoff is
selected on these predictions, so these are **development agreement estimates**,
not an independent final evaluation or human-gold accuracy claim. The role-enriched
sample's retention rate is not the full archive's expected tech share. Classifier
scores are not calibrated confidence probabilities.

References: [threshold selection](https://scikit-learn.org/stable/modules/classification_threshold.html),
[StratifiedGroupKFold](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.StratifiedGroupKFold.html).
""")
    markdown("""## Setup

The saved figures are embedded and can be viewed without executing cells. Locally,
use the project's Python environment and install matplotlib if regenerating figures.
For Colab, upload the generated `tech-filter-runtime.zip` in the following cell.
It contains whitelisted project source, the model, policy, public training sample
and checkpoints, metrics and the pinned plan. It contains no API keys, private
emails/CVs, reserved review sets, or raw archive files. A GPU is unnecessary.
""")
    code('''import sys, subprocess, zipfile
from pathlib import Path

IN_COLAB = "google.colab" in sys.modules
if not IN_COLAB:
    try:
        import google.colab
        IN_COLAB = True
    except ImportError:
        pass
if IN_COLAB:
    from google.colab import files, drive
    uploaded = files.upload()
    package = next(name for name in uploaded if name.endswith(".zip"))
    target = Path("/content/tech-filter")
    with zipfile.ZipFile(package) as archive:
        for item in archive.infolist():
            path = Path(item.filename)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Unsafe ZIP path")
        archive.extractall(target)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q",
                    str(target / "backend") + "[global-data]",
                    "-r", str(target / "requirements-filter.txt")], check=True)
    drive.mount("/content/drive")
else:
    print("Use the project environment. Charts require matplotlib.")
''')
    code(f'''import json
from pathlib import Path

ROOT = Path("/content/tech-filter") if IN_COLAB else Path.cwd()
if not (ROOT / "backend").is_dir() and (ROOT.parent / "backend").is_dir():
    ROOT = ROOT.parent
assert (ROOT / "backend").is_dir(), "Start this notebook from the repository root or notebooks/"
MODEL_DIR = ROOT / {model_rel!r}
SAMPLE = ROOT / {sample_rel!r}
LABELS = SAMPLE / "labels/fd345ff54d98fc98"
ANALYSIS = ROOT / {analysis_rel!r}
PLAN = ROOT / "data/processed/eligibility_filter/archive-plan.json"
report = json.loads((ANALYSIS / "report.json").read_text())
policy = json.loads((ANALYSIS / "policy.json").read_text())
print("Label counts:", report["label_counts"])
print("Label sources:", json.loads((MODEL_DIR / "manifest.json").read_text())["label_sources"])
print("Chosen score cutoff:", policy["cutoff"])
for name in ("selected_metrics", "default_metrics"):
    metric = report[name]
    f1 = 2 * metric["precision"] * metric["recall"] / (metric["precision"] + metric["recall"])
    print(name, {{key: metric[key] for key in ("cutoff", "precision", "recall", "accuracy", "retention")}}, "F1:", f1)
print(report["metrics_basis"])
''')
    markdown("""## Cutoff choice and figures

Select the largest cutoff at or below 0.50 that retains at least 98% of the
LLM-tech examples overall and at least 95% within each sampling group having
20 or more tech examples. For this run that cutoff is **0.14**. All scorable
records with score ≥ 0.14 remain candidates, including those between 0.14 and 0.50.
Missing/invalid evidence and matching training-uncertain records go to a separate
unresolved queue. They are not silently counted as non-tech.

PNG and PDF figures are saved under the analysis folder's `figures/` directory.
""")
    outputs = []
    for path in sorted((analysis / "figures").glob("*.png")):
        outputs.append({"output_type": "display_data", "metadata": {},
                        "data": {"image/png": base64.b64encode(path.read_bytes()).decode(),
                                 "text/plain": [path.name]}})
    code('''from IPython.display import Image, display
from skillgap.market.eligibility_figures import plot_report

for image in plot_report(ANALYSIS):
    display(Image(filename=str(image)))
''', outputs)
    markdown("""## Reproduce the cutoff analysis (optional)

This refits five small models on CPU; it does not call an LLM/API or alter the
saved production classifier. The public sample and matching labels are in the ZIP.
""")
    code('''RECOMPUTE_ANALYSIS = False
if RECOMPUTE_ANALYSIS:
    from skillgap.market.eligibility_policy import analyse
    regenerated = analyse(MODEL_DIR, SAMPLE, LABELS, ROOT / "data/processed/eligibility_policy")
    print("Analysis:", regenerated)
''')
    markdown("""## Full archive pass

The pinned source has 438 files (~52 GB), acquired through 13 October 2026.
The posting-date window begins 1 January 2025; October 2026 is partial.
The runner scores Parquet in bounded batches, reuses exact input scores, writes
one checkpoint per source file, and resumes without rescoring completed files.
It bypasses the old title admission rules. No GPU or LLM/API is involved here.

`origin` downloads one public, pinned, checksum-matched source file at a time
and removes that temporary copy afterward, avoiding a 52 GB Mac Drive cache.
`drive` reads the already archived source through a mounted Drive (useful on Colab).
Scratch SQLite files stay outside Drive and are only local processing indexes;
PostgreSQL remains the application's source of truth. Use one worker per run folder.

After all files are scored, consolidation retains a lifecycle if any observed
version passed, selects its highest-scoring retained version, and removes exact
company/title/text duplicates. Legacy lifecycle ambiguity and conflicting source
dates remain in provenance. Identical vacancies can be merged by exact-text dedup.
Full retained descriptions are preserved for the later LLM step.

Internal event files can omit the description of a losing version; all scores and raw
source pointers remain. Consolidation verifies that the selected version has its full
description. A compatible existing output run is resumed automatically. The selected
text can be later than posted_at, so temporal analysis must use observation provenance.

The outputs are `retained.jsonl.gz`, `rejected.jsonl.gz`, `unresolved.jsonl.gz`,
`outside_date_window.jsonl.gz`, source checkpoints, and `status.json`. Raw event-row
counts and consolidated identity counts are separate. A run is complete only after
all 438 sources and consolidation finish.
""")
    code('''from skillgap.market.eligibility_filter import run_archive

DRIVE_ROOT = Path("/content/drive/MyDrive/TemporalSkillsEngine/OpenJobData")
OUTPUT_ROOT = (DRIVE_ROOT / "eligibility_filter/archive" if IN_COLAB else
               ROOT / "data/processed/eligibility_filter/archive")
SCRATCH = (Path("/content/eligibility-filter-scratch") if IN_COLAB else
           ROOT / "data/staging/eligibility_filter")
SOURCE_MODE = "drive" if IN_COLAB else "origin"
RUN_ARCHIVE = False  # Turn on to start/resume; do not start a second worker for the same run.
MAX_NEW_FILES = None  # None = every remaining source; use 2 for a bounded session.
if RUN_ARCHIVE:
    result = run_archive(MODEL_DIR, ANALYSIS / "policy.json", PLAN, OUTPUT_ROOT,
                         SCRATCH, drive_root=DRIVE_ROOT, source_mode=SOURCE_MODE,
                         max_files=MAX_NEW_FILES, batch_size=128)
    print(json.dumps(result, indent=2))
''')
    code('''import matplotlib.pyplot as plt

statuses = sorted(OUTPUT_ROOT.glob("*/status.json"), key=lambda p: p.stat().st_mtime)
if statuses:
    status = json.loads(statuses[-1].read_text())
    print(json.dumps(status, indent=2))
    if status.get("complete"):
        counts = status["consolidation"]["counts"]
        names = ["retained", "rejected", "unresolved", "outside_date_window"]
        plt.bar(names, [counts.get(name, 0) for name in names])
        plt.ylabel("Consolidated records")
        plt.xticks(rotation=20)
        plt.title("Full archive filtering outcome")
        plt.show()
    else:
        print("Archive filtering is still incomplete; final cohort counts are pending.")
else:
    print("No archive pass has started in this output folder.")
''')
    notebook = {"nbformat": 4, "nbformat_minor": 5, "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python", "version": "3.12"},
        "report_policy_id": policy["policy_id"],
        "embedded_outputs": "Generated from the saved report and OOF scores; no notebook execution count claimed."},
        "cells": cells}
    for index, cell in enumerate(cells):
        cell["id"] = f"tech-filter-{index:02d}"
    notebook_path = root / "notebooks/tech_filter_classifier.ipynb"
    notebook_path.parent.mkdir(exist_ok=True)
    notebook_path.write_text(json.dumps(notebook, indent=1) + "\n")
    artifacts = root / "data/processed/eligibility_filter"
    artifacts.mkdir(parents=True, exist_ok=True)
    copied_plan = artifacts / "archive-plan.json"
    if plan.resolve() != copied_plan.resolve():
        shutil.copyfile(plan, copied_plan)
    package = artifacts / "tech-filter-runtime.zip"
    requirements = "\n".join(f"{name}=={value}" for name, value in policy["package_versions"].items())
    requirements += "\nmatplotlib>=3.9,<4\n"
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        def add(path):
            archive.write(path, path.relative_to(root).as_posix())
        add(root / "backend/pyproject.toml")
        for path in (root / "backend/src/skillgap").rglob("*"):
            if path.is_file() and path.suffix in {".py", ".json", ".yaml", ".yml", ".toml"}:
                add(path)
        for path in (root / model_rel).iterdir():
            if path.name in {"model.joblib", "manifest.json"}:
                add(path)
        for path in (root / sample_rel).iterdir():
            if path.name in {"sample.jsonl", "manifest.json"}:
                add(path)
        for path in (root / sample_rel / "labels/fd345ff54d98fc98").iterdir():
            if path.name == "manifest.json" or path.name.startswith("batch-"):
                add(path)
        for path in analysis.rglob("*"):
            if path.is_file():
                add(path)
        add(copied_plan)
        add(notebook_path)
        archive.writestr("requirements-filter.txt", requirements)
    print("Notebook:", notebook_path)
    print("CPU runtime ZIP:", package)
    return notebook_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    build(Path(__file__).resolve().parents[1], args.analysis, args.plan)
