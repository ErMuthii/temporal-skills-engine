"""Draw a reproducible, weighted candidate sample across months and title families."""

import argparse
import gzip
import hashlib
import heapq
import json
import math
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path


FAMILIES = (
    ("cloud_devops", r"cloud|devops|devsecops|platform|site reliability|\bsre\b|infrastructure"),
    ("cyber_network", r"cyber|security|network|\bsoc\b|penetration|\biam\b"),
    ("data_ai", r"\bdata\b|analytics|business intelligence|machine learning|\bml\b|\bai\b|database|\bbi\b"),
    ("ux_design", r"\bux\b|\bui\b|user experience|interaction design|product design|design system"),
    ("qa_testing", r"quality assurance|\bqa\b|test engineer|software test|\bsdet\b"),
    ("hardware_embedded", r"hardware|embedded|firmware|semiconductor|\bfpga\b|\bchip\b|robotic|\biot\b"),
    ("enterprise_apps", r"\berp\b|\bcrm\b|\bsap\b|salesforce|servicenow|enterprise application"),
    ("it_support", r"\bit\b|help.?desk|service desk|desktop support|technical support|systems? admin"),
    ("software", r"software|developer|programmer|front.?end|back.?end|full.?stack|mobile|web|api|integration"),
    ("product_delivery", r"product|project manager|program manager|scrum|agile|technical manager"),
)
PATTERNS = tuple((name, re.compile(pattern, re.I)) for name, pattern in FAMILIES)


def stratum(row: dict) -> str:
    conflict = row.get("posted_date_conflict") in (True, "True", "true", "1")
    date = row.get("observed_at") if conflict else row.get("posted_at")
    date = date or row.get("observed_at") or ""
    month = date[:7] if re.fullmatch(r"20\d\d-\d\d", date[:7]) else "unknown"
    title = row.get("title") or ""
    family = next((name for name, pattern in PATTERNS if pattern.search(title)), "other_titles")
    try:
        score = float(row.get("eligibility_score"))
    except (TypeError, ValueError):
        score = -1
    band = "low" if score < 0.35 else "mid" if score < 0.75 else "high"
    return f"{month}|{family}|{band}"


def rank(seed: str, kind: str, key: str) -> int:
    data = f"{seed}|{kind}|{key}".encode()
    return int.from_bytes(hashlib.blake2b(data, digest_size=8).digest(), "big")


def quotas(counts: Counter, size: int) -> dict[str, int]:
    target = min(size, sum(counts.values()))
    weights = {key: math.sqrt(count) for key, count in counts.items()}
    weight_total = sum(weights.values())
    ideal = {key: target * weight / weight_total for key, weight in weights.items()}
    result = {key: min(counts[key], int(value)) for key, value in ideal.items()}
    remaining = target - sum(result.values())
    order = sorted(counts, key=lambda key: (ideal[key] - int(ideal[key]), counts[key], key), reverse=True)
    while remaining:
        added = 0
        for key in order:
            if result[key] < counts[key]:
                result[key] += 1
                remaining -= 1
                added += 1
                if not remaining:
                    break
        if not added:
            raise RuntimeError("Could not allocate sample quota")
    return result


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("input/retained.jsonl.gz"))
    parser.add_argument("--output", type=Path, default=Path("input/stratified.jsonl.gz"))
    parser.add_argument("--package", type=Path, default=Path("sample-package"))
    parser.add_argument("--size", type=int, default=80000)
    parser.add_argument("--seed", default="tech-extraction-2026-10-31")
    args = parser.parse_args()
    if args.size < 1 or args.output.exists() or args.package.exists():
        raise ValueError("Size must be positive and sample output/package must be new")
    original = json.loads(Path("package.json").read_text())
    if sha256(args.input) != original["input_sha256"]:
        raise ValueError("Population archive checksum mismatch")
    counts = Counter()
    with gzip.open(args.input, "rt") as stream:
        for line in stream:
            counts[stratum(json.loads(line))] += 1
    if sum(counts.values()) != original["input_rows"]:
        raise ValueError("Population row count mismatch")
    take = quotas(counts, args.size)
    selected = defaultdict(list)
    with gzip.open(args.input, "rt") as stream:
        for ordinal, line in enumerate(stream):
            row = json.loads(line)
            bucket = stratum(row)
            limit = take[bucket]
            if not limit:
                continue
            score = rank(args.seed, "select", row["posting_key"])
            heap = selected[bucket]
            item = (-score, ordinal, row)
            if len(heap) < limit:
                heapq.heappush(heap, item)
            elif score < -heap[0][0]:
                heapq.heapreplace(heap, item)
    rows = []
    for bucket, heap in selected.items():
        if len(heap) != take[bucket]:
            raise ValueError(f"Short sample in {bucket}")
        for _, _, row in heap:
            row["sampling_stratum"] = bucket
            row["sampling_weight"] = counts[bucket] / take[bucket]
            rows.append(row)
    rows.sort(key=lambda row: rank(args.seed, "order", row["posting_key"]))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as stream:
        for row in rows:
            stream.write((json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    sample_sha = sha256(args.output)
    args.package.mkdir(parents=True)
    for name in ("system-prompt.txt", "job-extraction.schema.json"):
        shutil.copyfile(name, args.package / name)
    package = {**original, "input_rows": len(rows), "input_sha256": sample_sha}
    (args.package / "package.json").write_text(json.dumps(package, indent=2) + "\n")
    manifest = {"method": "sqrt-allocation; lowest deterministic hashes within strata; independently shuffled output",
                "seed": args.seed, "population_rows": sum(counts.values()),
                "population_sha256": original["input_sha256"], "sample_rows": len(rows),
                "sample_sha256": sample_sha, "stratum_counts": dict(sorted(counts.items())),
                "stratum_quotas": dict(sorted(take.items()))}
    (args.package / "sampling-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"sample_rows": len(rows), "sample_sha256": sample_sha,
                      "strata": len(counts), "output": str(args.output)}, indent=2))


if __name__ == "__main__":
    main()
