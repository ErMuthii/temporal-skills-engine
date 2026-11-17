"""Private review of the pinned global skill-extraction development sample."""

import hashlib
import json
from pathlib import Path
from typing import Any

from skillgap.market.cloud_eval import EVALUATION_VERSION
from skillgap.market.corpus import digest_json
from skillgap.market.skill_test_review import HEX_KEY, SkillTestReviewRepository

DEVELOPMENT_SAMPLE_ID = "03a5c5e61474339b47bc05a7dcad27daa854f8612616e2a93b1bae927d5357e5"
DEVELOPMENT_CORPUS_ID = "1609fe83ad48a23bd13938cc096b7af6b919b4ceef21873d0643fdfe14cd7a15"
MAX_SAMPLE_BYTES = 4_000_000


class SkillDevelopmentReviewRepository(SkillTestReviewRepository):
    def __init__(self, data_root: Path, taxonomy_file: Path):
        super().__init__(
            data_root, DEVELOPMENT_SAMPLE_ID, taxonomy_file,
            sample_group="skill_dev_samples",
        )

    def import_sample(self, manifest: dict[str, Any], sample_text: str) -> dict[str, Any]:
        """Accept only the original, checksum-bound 48-posting development set."""
        if (
            manifest.get("version") != EVALUATION_VERSION
            or manifest.get("sample_id") != DEVELOPMENT_SAMPLE_ID
            or manifest.get("corpus_id") != DEVELOPMENT_CORPUS_ID
            or manifest.get("source_complete") is not True
            or manifest.get("sample_count") != 48
            or manifest.get("excluded_sample_id") is not None
            or not isinstance(manifest.get("seed"), str)
            or not manifest["seed"].strip()
        ):
            raise ValueError("Select the original 48-posting development sample")
        raw = sample_text.encode("utf-8")
        if len(raw) > MAX_SAMPLE_BYTES or hashlib.sha256(raw).hexdigest() != manifest.get(
            "sample_sha256"
        ):
            raise ValueError("Development sample size or checksum is invalid")
        try:
            rows = [json.loads(line) for line in sample_text.split("\n") if line.strip()]
        except json.JSONDecodeError as error:
            raise ValueError("Development sample JSONL is invalid") from error
        keys = [row.get("posting_key") for row in rows if isinstance(row, dict)]
        if (
            len(rows) != 48
            or len(keys) != 48
            or any(not isinstance(key, str) or not HEX_KEY.fullmatch(key) for key in keys)
            or len(set(keys)) != 48
            or keys != manifest.get("heldout_posting_keys")
            or any(
                not isinstance(row.get("title"), str)
                or not isinstance(row.get("posted_at"), str)
                or not isinstance(row.get("description_text"), str)
                or not row["description_text"].strip()
                for row in rows
            )
            or digest_json(
                [EVALUATION_VERSION, DEVELOPMENT_CORPUS_ID, manifest["seed"], keys]
            ) != DEVELOPMENT_SAMPLE_ID
        ):
            raise ValueError("Development sample rows do not match its frozen manifest")
        self._skills()
        for name, content in (
            ("manifest.json", json.dumps(manifest, sort_keys=True)),
            ("sample.jsonl", sample_text),
        ):
            path = self.directory / name
            if path.exists() and path.read_text(encoding="utf-8") != content:
                raise ValueError("An imported development sample differs from these files")
            if not path.exists():
                self._atomic_write(path, content)
        return self.status()
