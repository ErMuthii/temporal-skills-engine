"""Rank O*NET vocabulary candidates in a frozen corpus without touching holdout data."""

import argparse
import json
from collections import Counter, deque
from pathlib import Path
from typing import Any

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import digest_json, iter_corpus_records, verified_corpus_manifest
from skillgap.market.onet_vocab import ONET_SHA256

DISCOVERY_VERSION = "onet-literal-discovery/v1"
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _lower(value: str) -> str:
    """Case-insensitive ASCII matching that preserves original character offsets."""
    return value.translate(ASCII_LOWER)


def _word(value: str) -> bool:
    return value.isalnum() or value == "_"


class LiteralMatcher:
    """Aho-Corasick matcher for fixed candidate names, with token boundaries."""

    def __init__(self, patterns: list[str]) -> None:
        self.patterns = patterns
        self.edges: list[dict[str, int]] = [{}]
        self.fail = [0]
        self.output: list[list[int]] = [[]]
        for index, pattern in enumerate(patterns):
            state = 0
            for letter in _lower(pattern):
                if letter not in self.edges[state]:
                    self.edges[state][letter] = len(self.edges)
                    self.edges.append({})
                    self.fail.append(0)
                    self.output.append([])
                state = self.edges[state][letter]
            self.output[state].append(index)
        queue = deque(self.edges[0].values())
        while queue:
            parent = queue.popleft()
            for letter, child in self.edges[parent].items():
                fallback = self.fail[parent]
                while fallback and letter not in self.edges[fallback]:
                    fallback = self.fail[fallback]
                self.fail[child] = self.edges[fallback].get(letter, 0)
                self.output[child].extend(self.output[self.fail[child]])
                queue.append(child)

    def find(self, text: str) -> dict[int, tuple[int, int]]:
        normalized = _lower(text)
        state = 0
        matches: dict[int, tuple[int, int]] = {}
        for end_index, letter in enumerate(normalized):
            while state and letter not in self.edges[state]:
                state = self.fail[state]
            state = self.edges[state].get(letter, 0)
            if not self.output[state]:
                continue
            end = end_index + 1
            for index in self.output[state]:
                if index in matches:
                    continue
                start = end - len(self.patterns[index])
                if start and _word(text[start - 1]):
                    continue
                if end < len(text) and _word(text[end]):
                    continue
                matches[index] = (start, end)
        return matches


def _verified_candidates(stage_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    manifest = json.loads((stage_dir / "manifest.json").read_text(encoding="utf-8"))
    if (
        manifest.get("stage_version") != "onet-software-candidates/v1"
        or manifest.get("source_sha256") != ONET_SHA256
    ):
        raise ValueError("Unrecognised O*NET candidate stage")
    path = stage_dir / "candidates.jsonl"
    digest = sha256_file(path)
    with path.open(encoding="utf-8") as handle:
        candidates = [json.loads(line) for line in handle if line.strip()]
    if len(candidates) != manifest.get("distinct_examples"):
        raise ValueError("O*NET candidate count differs from its manifest")
    if len({row["candidate_id"] for row in candidates}) != len(candidates):
        raise ValueError("Duplicate O*NET candidate IDs")
    return candidates, manifest, digest


def _verified_holdout(sample_dir: Path, corpus_id: str) -> tuple[set[str], dict[str, Any]]:
    manifest = json.loads((sample_dir / "manifest.json").read_text(encoding="utf-8"))
    sample = sample_dir / "sample.jsonl"
    if manifest.get("corpus_id") != corpus_id or sha256_file(sample) != manifest.get(
        "sample_sha256"
    ):
        raise ValueError("Test sample does not match the verified corpus")
    with sample.open(encoding="utf-8") as handle:
        keys = [json.loads(line)["posting_key"] for line in handle if line.strip()]
    if (
        len(keys) != manifest.get("sample_count")
        or len(keys) != len(set(keys))
        or set(keys) != set(manifest.get("heldout_posting_keys", []))
    ):
        raise ValueError("Test sample keys differ from its manifest")
    return set(keys), manifest


def discover_candidates(
    corpus_dir: Path, stage_dir: Path, test_sample_dir: Path, output_root: Path,
    *, limit: int | None = None,
) -> Path:
    """Write a versioned, immutable ranking; never include test descriptions."""
    corpus = verified_corpus_manifest(corpus_dir)
    if corpus.get("source_complete") is not True:
        raise ValueError("Candidate discovery requires a complete frozen corpus")
    candidates, stage, candidate_sha = _verified_candidates(stage_dir)
    excluded, test = _verified_holdout(test_sample_dir, corpus["corpus_id"])
    pending = [row for row in candidates if row.get("status") == "pending_review"]
    scannable = [row for row in pending if len(row["example"].strip()) >= 3]
    matcher = LiteralMatcher([row["example"] for row in scannable])
    counts: Counter[int] = Counter()
    evidence: dict[int, list[dict[str, Any]]] = {}
    scanned = seen = excluded_seen = 0
    for posting in iter_corpus_records(corpus_dir, corpus):
        seen += 1
        if posting.posting_key in excluded:
            excluded_seen += 1
            continue
        if limit is not None and scanned >= limit:
            continue
        scanned += 1
        for index, (start, end) in matcher.find(posting.description_text).items():
            counts[index] += 1
            examples = evidence.setdefault(index, [])
            if len(examples) < 3:
                left, right = max(0, start - 70), min(len(posting.description_text), end + 70)
                examples.append({
                    "posting_key": posting.posting_key,
                    "title": posting.title,
                    "role_family": posting.role_family,
                    "posted_at": posting.posted_at.isoformat(),
                    "start_char": start,
                    "end_char": end,
                    "surface": posting.description_text[start:end],
                    "excerpt": posting.description_text[left:right],
                })
    if seen != corpus["posting_count"] or excluded_seen != len(excluded):
        raise ValueError("Frozen corpus count or held-out exclusion mismatch")
    if limit is None and scanned + excluded_seen != seen:
        raise ValueError("Incomplete candidate scan")
    ranked = [
        {
            "candidate_id": row["candidate_id"],
            "example": row["example"],
            "unique_postings": counts[index],
            "hot_technology": row["hot_technology"],
            "in_demand_for_any_occupation": row["in_demand_for_any_occupation"],
            "occupations": row["occupations"],
            "elements": row["elements"],
            "evidence": evidence.get(index, []),
        }
        for index, row in enumerate(scannable)
    ]
    ranked.sort(key=lambda row: (-row["unique_postings"], str(row["example"]).casefold()))
    identity = {
        "version": DISCOVERY_VERSION,
        "corpus_id": corpus["corpus_id"],
        "postings_sha256": corpus["postings_sha256"],
        "candidate_stage_sha256": candidate_sha,
        "onet_source_sha256": stage["source_sha256"],
        "excluded_test_sample_id": test["sample_id"],
        "excluded_test_sample_sha256": test["sample_sha256"],
        "limit": limit,
    }
    output_dir = output_root / digest_json(identity)
    output_path = output_dir / "ranked.jsonl"
    if output_dir.exists():
        prior = json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))
        if prior.get("identity") != identity or sha256_file(output_path) != prior.get(
            "ranked_sha256"
        ):
            raise ValueError("Existing discovery artifact differs")
        return output_dir
    output_dir.mkdir(parents=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for row in ranked:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    (output_dir / "manifest.json").write_text(
        json.dumps({
            "identity": identity,
            "ranked_sha256": sha256_file(output_path),
            "corpus_postings": seen,
            "excluded_test_postings": excluded_seen,
            "scanned_postings": scanned,
            "pending_candidates": len(pending),
            "scannable_candidates": len(scannable),
            "candidates_with_matches": sum(value > 0 for value in counts.values()),
            "warning": "Literal proposals, not verified skills or market trend estimates.",
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument("--test-sample", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    destination = discover_candidates(
        args.corpus, args.stage, args.test_sample, args.output_root, limit=args.limit
    )
    print((destination / "manifest.json").read_text(encoding="utf-8"))
    print(f"Ranked candidates at {destination}")


if __name__ == "__main__":
    main()
