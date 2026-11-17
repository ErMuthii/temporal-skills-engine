"""Turn silver labels into GLiNER fine-tuning data, re-checking evaluation leakage.

Inputs are unverified silver labels and the frozen corpus text. Outputs are training and
validation windows in GLiNER's format. The validation split is for early stopping only; it is
silver too and is never an accuracy estimate. Accuracy comes from human gold labels.
"""

import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import digest_json, iter_corpus_records, verified_corpus_manifest
from skillgap.market.silver_labels import load_excluded

VERSION = "extractor-data/v1"
LABEL = "technical skill"
# Identical to GLiNER 0.2.24's WhitespaceTokenSplitter, so training tokens match inference.
WORD = re.compile(r"\w+(?:[-_]\w+)*|\S")
WINDOW_WORDS = 120  # the encoder is limited to 384 sub-tokens; stay well inside it
MAX_SPAN_WORDS = 12  # GLiNER's default maximum entity width


def tokenize(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(), m.start(), m.end()) for m in WORD.finditer(text)]


def align_spans(
    tokens: list[tuple[str, int, int]], mentions: list[dict[str, Any]]
) -> tuple[list[tuple[int, int]], Counter[str]]:
    """Map character spans to inclusive token spans; drop any that do not align exactly."""
    by_start = {start: index for index, (_, start, _) in enumerate(tokens)}
    by_end = {end: index for index, (_, _, end) in enumerate(tokens)}
    spans: list[tuple[int, int]] = []
    dropped = Counter[str]()
    for mention in mentions:
        first = by_start.get(mention["start_char"])
        last = by_end.get(mention["end_char"])
        if first is None or last is None or last < first:
            dropped["misaligned_with_tokens"] += 1
        elif last - first + 1 > MAX_SPAN_WORDS:
            dropped["wider_than_model_limit"] += 1
        else:
            spans.append((first, last))
    return sorted(set(spans)), dropped


def split_windows(
    token_count: int, spans: list[tuple[int, int]], size: int = WINDOW_WORDS
) -> list[tuple[int, int]]:
    """Consecutive windows of about `size` words that never cut through a labelled span."""
    windows: list[tuple[int, int]] = []
    low = 0
    while low < token_count:
        high = min(token_count, low + size)
        moved = True
        while moved and high < token_count:
            moved = False
            for first, last in spans:
                if first < high <= last:
                    high = last + 1
                    moved = True
        windows.append((low, high))
        low = high
    return windows


def examples_for(
    text: str, mentions: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], Counter[str]]:
    tokens = tokenize(text)
    spans, dropped = align_spans(tokens, mentions)
    examples = []
    for low, high in split_windows(len(tokens), spans):
        inside = [(a - low, b - low, LABEL) for a, b in spans if a >= low and b < high]
        examples.append({
            "tokenized_text": [word for word, _, _ in tokens[low:high]],
            "ner": [list(item) for item in inside],
        })
    return examples, dropped


def _is_validation(seed: str, posting_key: str, fraction: float) -> bool:
    bucket = int(hashlib.sha256(f"{seed}:{posting_key}".encode()).hexdigest(), 16) % 10_000
    return bucket < fraction * 10_000


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def _count_spans(items: list[dict[str, Any]]) -> int:
    return sum(len(item["ner"]) for item in items)


def build_extractor_data(
    silver_dirs: list[Path],
    corpus: Path,
    output_root: Path,
    exclude_sample_dirs: list[Path],
    *,
    validation_fraction: float = 0.15,
    seed: str = "extractor-split-v1",
) -> dict[str, Any]:
    if not silver_dirs:
        raise ValueError("Pass at least one completed or partial silver-label run directory")
    if not 0 < validation_fraction < 0.5:
        raise ValueError("Use a validation fraction between 0 and 0.5")
    manifest = verified_corpus_manifest(corpus)
    excluded = load_excluded(exclude_sample_dirs, manifest["corpus_id"])

    rows: dict[str, dict[str, Any]] = {}
    plan_ids: list[str] = []
    for directory in silver_dirs:
        plan = json.loads((directory / "plan.json").read_text(encoding="utf-8"))
        if plan.get("corpus_id") != manifest["corpus_id"]:
            raise ValueError(f"Silver run {directory.name} belongs to another corpus")
        plan_ids.append(directory.name)
        labels = directory / "labels.jsonl"
        if not labels.exists():
            continue
        with labels.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    row = json.loads(line)
                    rows[row["posting_key"]] = row  # later runs win for a repeated posting

    skipped = Counter[str]()
    wanted: dict[str, dict[str, Any]] = {}
    for key, row in rows.items():
        if key in excluded.keys:
            skipped["dropped_evaluation_overlap"] += 1
        elif row["technical_role"] is not True:
            skipped["not_a_clear_technical_role"] += 1
        else:
            wanted[key] = row

    train: list[dict[str, Any]] = []
    validation: list[dict[str, Any]] = []
    index: list[dict[str, Any]] = []
    dropped_spans = Counter[str]()
    postings_used = Counter[str]()
    found: set[str] = set()
    for posting in iter_corpus_records(corpus, manifest):
        row = wanted.get(posting.posting_key)
        if row is None:
            continue
        found.add(posting.posting_key)
        if row["text_sha256"] != posting.text_sha256:
            raise ValueError("A silver label does not match the frozen corpus text")
        if posting.text_sha256 in excluded.text_hashes:
            skipped["dropped_evaluation_overlap"] += 1
            continue
        examples, dropped = examples_for(posting.description_text, row["mentions"])
        dropped_spans.update(dropped)
        target = (
            validation if _is_validation(seed, posting.posting_key, validation_fraction) else train
        )
        postings_used["validation" if target is validation else "train"] += 1
        for number, example in enumerate(examples):
            target.append(example)
            index.append({"posting_key": posting.posting_key, "window": number,
                          "split": "validation" if target is validation else "train"})
    if missing := set(wanted) - found:
        raise ValueError(f"{len(missing)} labelled postings are not in the frozen corpus")
    if not train or not validation:
        raise ValueError(
            "Need labelled technical postings for both splits; label more postings first"
        )

    identity = {
        "version": VERSION, "corpus_id": manifest["corpus_id"], "silver_runs": sorted(plan_ids),
        "silver_labels_sha256": digest_json(
            [(key, rows[key]["text_sha256"], rows[key]["mentions"]) for key in sorted(wanted)]
        ),
        "validation_fraction": validation_fraction, "seed": seed, "label": LABEL,
        "window_words": WINDOW_WORDS, "excluded_sample_ids": sorted(excluded.sample_ids),
    }
    dataset_id = digest_json(identity)
    final = output_root / dataset_id
    summary = {
        "dataset_id": dataset_id,
        "postings": dict(postings_used),
        "windows": {"train": len(train), "validation": len(validation)},
        "spans": {"train": _count_spans(train), "validation": _count_spans(validation)},
        "windows_without_spans": sum(not item["ner"] for item in train + validation),
        "skipped_postings": dict(skipped),
        "dropped_spans": dict(dropped_spans),
        "directory": str(final),
    }
    if final.exists():
        return {**summary, "reused_existing": True}

    output_root.mkdir(parents=True, exist_ok=True)
    build = Path(tempfile.mkdtemp(dir=output_root, prefix=".build-"))
    _write(build / "train.jsonl", train)
    _write(build / "validation.jsonl", validation)
    _write(build / "index.jsonl", index)
    (build / "manifest.json").write_text(json.dumps({
        **identity, **summary,
        "train_sha256": sha256_file(build / "train.jsonl"),
        "validation_sha256": sha256_file(build / "validation.jsonl"),
        "limitations": [
            "Labels are unverified silver output; spans may be wrong or missing.",
            "The validation split is silver too: use it for early stopping, never as accuracy.",
            "Report accuracy only on human gold labels from postings excluded from this data.",
            "Only technical-role postings are included, so the model sees no non-tech text.",
        ],
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.rename(build, final)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver-run", action="append", required=True, type=Path)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--exclude-sample-dir", action="append", default=[], type=Path)
    parser.add_argument("--validation-fraction", type=float, default=0.15)
    args = parser.parse_args()
    print(json.dumps(build_extractor_data(
        args.silver_run, args.corpus, args.output_root, args.exclude_sample_dir,
        validation_fraction=args.validation_fraction,
    ), indent=2))


if __name__ == "__main__":
    main()
