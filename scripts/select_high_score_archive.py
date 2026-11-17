"""Select already-scored postings for a higher-priority extraction cohort."""

import argparse
import gzip
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.75)
    parser.add_argument("--expected-input-sha256")
    args = parser.parse_args()
    if not 0 <= args.threshold <= 1:
        raise ValueError("Threshold must be between zero and one")
    manifest_path = args.output.with_suffix(args.output.suffix + ".manifest.json")
    if args.output.exists() or manifest_path.exists():
        raise FileExistsError("Output or manifest already exists")
    input_sha256 = sha256(args.input)
    if args.expected_input_sha256 and input_sha256 != args.expected_input_sha256:
        raise ValueError("Input archive checksum does not match the expected source")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    total = 0
    selected = 0
    months = Counter()
    scores = Counter()
    try:
        with gzip.open(args.input, "rb") as source, temporary.open("wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as target:
                for line in source:
                    row = json.loads(line)
                    total += 1
                    score = float(row["eligibility_score"])
                    if not math.isfinite(score) or not 0 <= score <= 1:
                        raise ValueError(f"Invalid eligibility score at row {total}")
                    scores[f"{min(9, int(score * 10)) / 10:.1f}"] += 1
                    if score < args.threshold:
                        continue
                    if row.get("decision") != "retained":
                        raise ValueError(f"Selected row {total} is not retained")
                    target.write(line)
                    selected += 1
                    date = row.get("posted_at") or row.get("observed_at") or "unknown"
                    months[date[:7]] += 1
        temporary.replace(args.output)
    finally:
        temporary.unlink(missing_ok=True)

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "selection": "eligibility_score >= threshold from existing retained archive",
        "threshold": args.threshold,
        "input": str(args.input),
        "input_sha256": input_sha256,
        "input_rows": total,
        "output": str(args.output),
        "output_sha256": sha256(args.output),
        "output_rows": selected,
        "output_bytes": args.output.stat().st_size,
        "score_histogram_input": dict(sorted(scores.items())),
        "selected_posting_months": dict(sorted(months.items())),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
