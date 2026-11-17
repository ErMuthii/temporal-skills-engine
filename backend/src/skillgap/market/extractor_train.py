"""Fine-tune GLiNER on extractor-data/v1 windows. Run on a GPU (for example Colab).

Training data are unverified silver labels. The held-out validation split guides early stopping
only; accuracy is measured separately by extractor_eval against human gold labels.
"""

import argparse
import importlib
import json
import math
import os
import time
from pathlib import Path
from typing import Any

from skillgap.core.config import settings
from skillgap.extraction.engine import MODEL_REVISION
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.extractor_data import LABEL

BASE_MODEL = "urchade/gliner_small-v2.1"


def prefer_local_model_cache() -> None:
    """GLiNER also loads its backbone tokenizer; reuse the project's pinned local cache if any."""
    if settings.model_cache_root.exists():
        os.environ.setdefault("HF_HOME", str(settings.model_cache_root))
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


Rows = list[dict[str, Any]]


def load_dataset(directory: Path) -> tuple[Rows, Rows, dict[str, Any]]:
    """Read the windows, refusing files that no longer match their recorded checksums."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    for name in ("train", "validation"):
        if sha256_file(directory / f"{name}.jsonl") != manifest[f"{name}_sha256"]:
            raise ValueError(f"{name}.jsonl no longer matches its manifest; rebuild the dataset")

    def read(name: str) -> Rows:
        with (directory / f"{name}.jsonl").open(encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    return read("train"), read("validation"), manifest


def train(
    dataset_dir: Path,
    output_dir: Path,
    *,
    base_model: str = BASE_MODEL,
    revision: str | None = MODEL_REVISION,
    epochs: int = 5,
    batch_size: int = 8,
    learning_rate: float = 5e-6,
    others_learning_rate: float = 1e-5,
    max_steps: int | None = None,
    use_cpu: bool = False,
    gliner_module: Any = None,
) -> dict[str, Any]:
    train_rows, validation_rows, data_manifest = load_dataset(dataset_dir)
    # Without a fixed label set, a batch whose windows all lack skills (most windows do) has no
    # label classes at all and GLiNER's loss cannot reshape it.
    train_rows = [{**row, "ner_labels": [LABEL]} for row in train_rows]
    validation_rows = [{**row, "ner_labels": [LABEL]} for row in validation_rows]
    final = output_dir / "final"
    if final.exists():
        raise ValueError("This output directory already holds a trained model; choose a new one")
    prefer_local_model_cache()
    module = gliner_module or importlib.import_module("gliner")
    # A pinned revision applies to a hub id; a local checkpoint path is already fixed.
    options: dict[str, Any] = (
        {"revision": revision} if revision and not Path(base_model).exists() else {}
    )
    model = module.GLiNER.from_pretrained(base_model, **options)
    steps = max_steps or math.ceil(len(train_rows) / batch_size) * epochs
    started = time.time()
    trainer = model.train_model(
        train_rows, validation_rows,
        output_dir=str(output_dir / "checkpoints"),
        learning_rate=learning_rate, others_lr=others_learning_rate,
        per_device_train_batch_size=batch_size, per_device_eval_batch_size=batch_size,
        max_steps=steps, save_steps=max(1, steps // 5), save_total_limit=2,
        logging_steps=max(1, steps // 20), eval_strategy="steps",
        eval_steps=max(1, steps // 10), use_cpu=use_cpu, bf16=False, report_to="none",
    )
    final.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(final))
    history = [
        {key: entry[key] for key in ("step", "epoch", "loss", "eval_loss", "learning_rate")
         if key in entry}
        for entry in getattr(getattr(trainer, "state", None), "log_history", [])
        if "loss" in entry or "eval_loss" in entry
    ]
    (output_dir / "history.json").write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")
    record = {
        "base_model": base_model, "base_revision": revision if options else None,
        "dataset_id": data_manifest["dataset_id"],
        "train_sha256": data_manifest["train_sha256"],
        "validation_sha256": data_manifest["validation_sha256"],
        "train_windows": len(train_rows), "validation_windows": len(validation_rows),
        "epochs": epochs, "max_steps": steps, "batch_size": batch_size,
        "learning_rate": learning_rate, "others_learning_rate": others_learning_rate,
        "seconds": round(time.time() - started, 1),
        "silver_labels_notice": "Trained on unverified silver labels; see extractor_eval for "
                                "accuracy against human gold labels.",
    }
    (output_dir / "training.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--base-model", default=BASE_MODEL)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--learning-rate", type=float, default=5e-6)
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()
    print(json.dumps(train(
        args.dataset_dir, args.output_dir, base_model=args.base_model, epochs=args.epochs,
        batch_size=args.batch_size, learning_rate=args.learning_rate, max_steps=args.max_steps,
        use_cpu=args.cpu,
    ), indent=2))


if __name__ == "__main__":
    main()
