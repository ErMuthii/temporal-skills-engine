"""Blind, local human labels for a frozen global skill-extraction test sample."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HEX_KEY = re.compile(r"[0-9a-f]{64}\Z")


class SkillTestReviewRepository:
    def __init__(self, data_root: Path, sample_id: str, taxonomy_file: Path,
                 *, sample_group: str = "skill_test_samples"):
        if not HEX_KEY.fullmatch(sample_id):
            raise ValueError("Invalid frozen skill-test sample ID")
        if sample_group not in {"skill_test_samples", "skill_dev_samples"}:
            raise ValueError("Unknown skill review sample group")
        self.directory = data_root / "processed" / sample_group / "evaluations" / sample_id
        self.sample_id = sample_id
        self.taxonomy_file = taxonomy_file

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".skill-test-review-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _sample(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        manifest = json.loads((self.directory / "manifest.json").read_text(encoding="utf-8"))
        if (manifest.get("sample_id") != self.sample_id
                or manifest.get("version") != "openjob-independent-review/v1"
                or manifest.get("source_complete") is not True):
            raise ValueError("Frozen skill-test manifest is invalid")
        raw = (self.directory / "sample.jsonl").read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest.get("sample_sha256"):
            raise ValueError("Frozen skill-test sample checksum mismatch")
        source_rows = [json.loads(line) for line in raw.decode("utf-8").split("\n") if line]
        if (len(source_rows) != manifest.get("sample_count")
                or [row.get("posting_key") for row in source_rows]
                != manifest.get("heldout_posting_keys")):
            raise ValueError("Frozen skill-test posting keys do not match the manifest")
        if len({row.get("posting_key") for row in source_rows}) != len(source_rows):
            raise ValueError("Frozen skill-test sample contains duplicate posting keys")
        rows = []
        for row in source_rows:
            key = row.get("posting_key")
            text = row.get("description_text")
            if (not isinstance(key, str) or not HEX_KEY.fullmatch(key)
                    or not isinstance(text, str) or not text.strip()
                    or not isinstance(row.get("title"), str)
                    or not isinstance(row.get("posted_at"), str)):
                raise ValueError("Frozen skill-test row is invalid")
            # Explicit allowlist: source sample rows may contain old model predictions.
            rows.append({
                "posting_key": key,
                "title": row["title"],
                "posted_at": row["posted_at"],
                "description_text": text,
                "source_text_sha256": hashlib.sha256(text.encode()).hexdigest(),
            })
        return manifest, rows

    def _skills(self) -> list[dict[str, Any]]:
        taxonomy = json.loads(self.taxonomy_file.read_text(encoding="utf-8"))
        terms = taxonomy.get("terms")
        if not isinstance(terms, list) or not isinstance(taxonomy.get("version"), str):
            raise ValueError("Skill-test taxonomy is invalid")
        skills = [
            {"id": term["id"], "name": term["name"], "aliases": term.get("aliases", [])}
            for term in terms
        ]
        if len({term["id"] for term in skills}) != len(skills):
            raise ValueError("Skill-test taxonomy contains duplicate IDs")
        return sorted(skills, key=lambda term: term["name"].casefold())

    def _reviews(self, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        path = self.directory / "human-reviews.jsonl"
        reviews = (
            [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]
            if path.exists() else []
        )
        keys = {row["posting_key"] for row in rows}
        by_key = {row["posting_key"]: row for row in reviews}
        if len(by_key) != len(reviews) or not set(by_key).issubset(keys):
            raise ValueError("Saved skill-test reviews are inconsistent with the sample")
        source_by_key = {row["posting_key"]: row for row in rows}
        taxonomy_ids = {skill["id"] for skill in self._skills()}
        for key, review in by_key.items():
            source = source_by_key[key]
            if (review.get("sample_id") != self.sample_id
                    or review.get("source_text_sha256") != source["source_text_sha256"]
                    or type(review.get("technical_role")) is not bool
                    or not isinstance(review.get("gold_mentions"), list)
                    or type(review.get("revision")) is not int
                    or review["revision"] < 1):
                raise ValueError("Saved skill-test review is stale or invalid")
            seen: set[tuple[int, int]] = set()
            for mention in review["gold_mentions"]:
                if not isinstance(mention, dict):
                    raise ValueError("Saved skill-test review contains an invalid mention")
                start, end = mention.get("start_char"), mention.get("end_char")
                if (type(start) is not int or type(end) is not int
                        or not 0 <= start < end <= len(source["description_text"])
                        or (start, end) in seen
                        or (mention.get("skill_id") is not None
                            and mention["skill_id"] not in taxonomy_ids)
                        or (not review["technical_role"] and review["gold_mentions"])):
                    raise ValueError("Saved skill-test review contains an invalid mention")
                seen.add((start, end))
        return by_key

    @staticmethod
    def _item(row: dict[str, Any], label: dict[str, Any] | None) -> dict[str, Any]:
        return {**row, "label": label}

    def status(self) -> dict[str, Any]:
        manifest, rows = self._sample()
        reviews = self._reviews(rows)
        return {"sample_id": manifest["sample_id"], "total": len(rows),
                "labelled": len(reviews), "pending": len(rows) - len(reviews)}

    def skills(self) -> list[dict[str, Any]]:
        self._sample()
        return self._skills()

    def next_item(self) -> dict[str, Any] | None:
        _, rows = self._sample()
        reviews = self._reviews(rows)
        return next((self._item(row, None) for row in rows if row["posting_key"] not in reviews),
                    None)

    def reviewed_items(self) -> list[dict[str, Any]]:
        _, rows = self._sample()
        reviews = self._reviews(rows)
        return [
            {"posting_key": row["posting_key"], "title": row["title"],
             "technical_role": reviews[row["posting_key"]]["technical_role"],
             "mention_count": len(reviews[row["posting_key"]]["gold_mentions"])}
            for row in rows if row["posting_key"] in reviews
        ]

    def get_item(self, key: str) -> dict[str, Any] | None:
        _, rows = self._sample()
        reviews = self._reviews(rows)
        return next((self._item(row, reviews.get(key)) for row in rows
                     if row["posting_key"] == key), None)

    def save(self, key: str, source_hash: str, technical_role: bool,
             mentions: list[dict[str, Any]], note: str, expected_revision: int) -> dict[str, Any]:
        manifest, rows = self._sample()
        row = next((item for item in rows if item["posting_key"] == key), None)
        if row is None:
            raise KeyError("Posting is not in the frozen skill-test sample")
        if row["source_text_sha256"] != source_hash:
            raise ValueError("Source text changed; reload before saving")
        if type(technical_role) is not bool:
            raise ValueError("Technical-role decision must be true or false")
        with (self.directory / ".human-reviews.lock").open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                return self._save_locked(manifest, rows, row, key, source_hash,
                                         technical_role, mentions, note, expected_revision)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _save_locked(self, manifest: dict[str, Any], rows: list[dict[str, Any]],
                     row: dict[str, Any], key: str, source_hash: str, technical_role: bool,
                     mentions: list[dict[str, Any]], note: str,
                     expected_revision: int) -> dict[str, Any]:
        reviews = self._reviews(rows)
        current_revision = reviews.get(key, {}).get("revision", 0)
        if expected_revision != current_revision:
            raise FileExistsError("This review changed elsewhere; reload before revising")
        if not technical_role and mentions:
            raise ValueError("A nontechnical posting cannot have technical skill spans")
        if len(mentions) > 100:
            raise ValueError("Too many skill spans for one posting")
        skill_ids = {skill["id"] for skill in self._skills()}
        seen: set[tuple[int, int]] = set()
        clean_mentions = []
        for mention in mentions:
            start, end, skill_id = (mention.get("start_char"), mention.get("end_char"),
                                    mention.get("skill_id"))
            if (type(start) is not int or type(end) is not int
                    or not 0 <= start < end <= len(row["description_text"])
                    or not row["description_text"][start:end].strip()
                    or (skill_id is not None and skill_id not in skill_ids)
                    or (start, end) in seen):
                raise ValueError("Invalid or duplicate skill span or taxonomy ID")
            seen.add((start, end))
            clean_mentions.append({"start_char": start, "end_char": end, "skill_id": skill_id})
        label = {
            "posting_key": key,
            "technical_role": technical_role,
            "gold_mentions": sorted(clean_mentions, key=lambda item: (item["start_char"],
                                                                   item["end_char"])),
            "source_text_sha256": source_hash,
            "sample_id": manifest["sample_id"],
            "review_method": "blind_manual",
            "note": note.strip(),
            "revision": current_revision + 1,
            "reviewed_at": datetime.now(UTC).isoformat(),
        }
        reviews[key] = label
        content = "".join(
            json.dumps(reviews[row["posting_key"]], sort_keys=True) + "\n"
            for row in rows if row["posting_key"] in reviews
        )
        self._atomic_write(self.directory / "human-reviews.jsonl", content)
        return self._item(row, label)

    def export_reviews(self) -> str:
        _, rows = self._sample()
        reviews = self._reviews(rows)
        return "".join(json.dumps(reviews[row["posting_key"]], sort_keys=True) + "\n"
                       for row in rows if row["posting_key"] in reviews)
