"""Prepare the A40's disjoint share of the frozen high-score archive."""

import gzip
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/processed/extraction_planning/high_score_075/retained-high-075.jsonl.gz"
DEST = ROOT / "data/processed/extraction_planning/high_score_075/runpod-buckets-01-47.jsonl.gz"
BUCKETS = 64
OWNED = set(range(1, 48))


def sha256(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def bucket(posting_key: str) -> int:
    digest = hashlib.blake2b(posting_key.encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big") % BUCKETS


def main() -> None:
    source_manifest = json.loads(SOURCE.with_suffix(SOURCE.suffix + ".manifest.json").read_text())
    if sha256(SOURCE) != source_manifest["output_sha256"]:
        raise ValueError("High-score source checksum changed")
    manifest_path = DEST.with_suffix(DEST.suffix + ".manifest.json")
    if DEST.exists() or manifest_path.exists():
        raise FileExistsError("A40 input or manifest already exists; do not overwrite a run input")
    temporary = DEST.with_suffix(DEST.suffix + ".tmp")
    counts = Counter()
    seen = set()
    try:
        with gzip.open(SOURCE, "rb") as source, temporary.open("wb") as raw:
            with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as target:
                for line in source:
                    row = json.loads(line)
                    key = row["posting_key"]
                    if key in seen:
                        raise ValueError(f"Duplicate posting key in high-score archive: {key}")
                    seen.add(key)
                    slot = bucket(key)
                    counts[slot] += 1
                    if slot in OWNED:
                        target.write(line)
        if len(seen) != source_manifest["output_rows"]:
            raise ValueError("High-score input row count changed")
        os.replace(temporary, DEST)
    finally:
        temporary.unlink(missing_ok=True)
    manifest = {
        "input": str(SOURCE.relative_to(ROOT)),
        "input_sha256": source_manifest["output_sha256"],
        "input_rows": len(seen),
        "selection": "blake2b(posting_key, digest_size=8) as big-endian integer modulo 64",
        "owned_buckets": sorted(OWNED),
        "reserved_buckets": {"colab_existing": [0], "other_workers": list(range(48, 64))},
        "output": str(DEST.relative_to(ROOT)),
        "output_sha256": sha256(DEST),
        "output_rows": sum(counts[i] for i in OWNED),
        "bucket_counts": {str(i): counts[i] for i in range(BUCKETS)},
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({k: manifest[k] for k in ("output", "output_rows", "output_sha256")}, indent=2))


if __name__ == "__main__":
    main()
