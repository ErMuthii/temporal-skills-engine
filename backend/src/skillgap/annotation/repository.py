"""Local review-file orchestration shared by the annotation HTTP workflow."""

from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import Literal

from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem, VacancyLabel
from skillgap.ingestion.manifest import utc_now
from skillgap.preprocessing.models import StagedEmailAlertInput
from skillgap.preprocessing.vacancy_splitter import BOUNDARY_VERSION, split_alert

ReviewStratum = Literal["fallback", "explicit_multi", "explicit_single"]
_save_lock = Lock()


class InvalidAnnotation(ValueError):
    """The submitted label does not fit its source email."""


class ReviewRepository:
    """Use the existing private JSONL files; never copy source text into labels."""

    def __init__(
        self, data_root: Path, queue: Literal["development", "train_pool"] = "development"
    ) -> None:
        self.data_root = data_root
        self.queue = queue
        prefix = "train_" if queue == "train_pool" else ""
        self.alerts_path = data_root / "staging" / "job_alert_emails.jsonl"
        self.sample_path = data_root / "annotations" / f"{prefix}review_sample.jsonl"
        self.labels_path = data_root / "annotations" / f"{prefix}alert_labels.jsonl"

    def _sample(self) -> list[SampleItem]:
        if self.queue == "train_pool":
            from skillgap.annotation.training import checked_training_sample

            return checked_training_sample(self.data_root)
        sample = read_jsonl(self.sample_path, SampleItem)
        if len({item.message_key for item in sample}) != len(sample):
            raise ValueError("Sample contains duplicate message keys")
        return sample

    def _labels(self) -> list[AlertAnnotation]:
        labels = read_jsonl(self.labels_path, AlertAnnotation) if self.labels_path.exists() else []
        if len({label.message_key for label in labels}) != len(labels):
            raise ValueError("Labels contain duplicate message keys")
        return labels

    def _alert(self, item: SampleItem) -> StagedEmailAlertInput:
        alerts = read_jsonl(self.alerts_path, StagedEmailAlertInput)
        matching = [alert for alert in alerts if alert.message_key == item.message_key]
        if len(matching) != 1 or matching[0].content_hash != item.source_content_hash:
            raise ValueError("Sample source is missing or changed")
        return matching[0]

    def status(self) -> dict[str, object]:
        sample = self._sample()
        by_label = {label.message_key: label for label in self._labels()}
        counts: dict[str, dict[str, int]] = {}
        for stratum in ("fallback", "explicit_multi", "explicit_single"):
            items = [item for item in sample if item.stratum == stratum]
            counts[stratum] = {
                "total": len(items),
                "pending": sum(item.message_key not in by_label for item in items),
                "labelled": sum(
                    item.message_key in by_label
                    and by_label[item.message_key].decision != "deferred"
                    for item in items
                ),
                "deferred": sum(
                    item.message_key in by_label
                    and by_label[item.message_key].decision == "deferred"
                    for item in items
                ),
            }
        return {"total": len(sample), "by_stratum": counts}

    def next_item(self, stratum: ReviewStratum | None = "fallback") -> dict[str, object] | None:
        labels = {label.message_key for label in self._labels()}
        for item in self._sample():
            if (stratum is None or item.stratum == stratum) and item.message_key not in labels:
                return self._item_payload(item)
        return None

    def get_item(self, message_key: str) -> dict[str, object] | None:
        item = next((row for row in self._sample() if row.message_key == message_key), None)
        return self._item_payload(item) if item is not None else None

    def _item_payload(self, item: SampleItem) -> dict[str, object]:
        alert = self._alert(item)
        label = next((row for row in self._labels() if row.message_key == item.message_key), None)
        return {
            "message_key": item.message_key,
            "source_content_hash": item.source_content_hash,
            "source_message_index": item.source_message_index,
            "source_year": item.source_year,
            "stratum": item.stratum,
            "sent_at": alert.sent_at,
            "subject": alert.subject,
            "lines": alert.text.splitlines(),
            "label": label,
        }

    def labelled_items(self) -> list[dict[str, object]]:
        labels = {label.message_key: label for label in self._labels()}
        return [
            {
                "message_key": item.message_key,
                "source_message_index": item.source_message_index,
                "source_year": item.source_year,
                "stratum": item.stratum,
                "decision": labels[item.message_key].decision,
            }
            for item in self._sample()
            if item.message_key in labels
        ]

    def boundary_proposals(self, message_key: str) -> dict[str, object]:
        if self.queue != "train_pool":
            raise KeyError("Boundary assistance is restricted to the training queue")
        item = next((row for row in self._sample() if row.message_key == message_key), None)
        if item is None:
            raise KeyError("Alert is not in the training sample")
        result = split_alert(self._alert(item))
        return {
            "source_content_hash": item.source_content_hash,
            "version": BOUNDARY_VERSION,
            "state": "fallback" if result.used_fallback else "proposed",
            "proposals": []
            if result.used_fallback
            else [
                {
                    "start_line": row.source_start_line,
                    "end_line": row.source_end_line,
                    "title": row.title_candidate,
                    "method": row.split_method,
                    "warnings": row.warnings,
                }
                for row in result.candidates
            ],
            "interpretation": "Unverified rule-based boundaries; not jobs or accuracy scores.",
        }

    def save(
        self,
        message_key: str,
        decision: Literal["job_alert", "not_job", "unclear", "deferred"],
        vacancies: list[VacancyLabel],
        *,
        replace: bool = False,
        review_method: Literal["manual", "assisted"] = "manual",
        boundary_proposal_version: str | None = None,
        boundaries_confirmed: bool = False,
    ) -> AlertAnnotation:
        with _save_lock:
            if review_method == "assisted":
                if self.queue != "train_pool" or boundary_proposal_version != BOUNDARY_VERSION:
                    raise InvalidAnnotation(
                        "Boundary assistance requires the current training proposal version"
                    )
                if decision == "job_alert" and not boundaries_confirmed:
                    raise InvalidAnnotation(
                        "Confirm proposed boundaries and relevance before saving"
                    )
            item = next((row for row in self._sample() if row.message_key == message_key), None)
            if item is None:
                raise KeyError("Message key is absent from the review sample")
            alert = self._alert(item)
            labels = self._labels()
            by_label = {label.message_key: label for label in labels}
            if message_key in by_label and not replace:
                raise FileExistsError("This alert is already labelled")
            if (
                message_key in by_label
                and by_label[message_key].source_content_hash != item.source_content_hash
            ):
                raise ValueError("Existing label refers to an older source version")
            line_count = len(alert.text.splitlines())
            if any(vacancy.end_line > line_count for vacancy in vacancies):
                raise InvalidAnnotation("Vacancy line range exceeds the source message")
            label = AlertAnnotation(
                message_key=message_key,
                source_content_hash=item.source_content_hash,
                annotated_at=utc_now().isoformat(),
                decision=decision,
                vacancies=vacancies,
                review_method=review_method,
                boundary_proposal_version=boundary_proposal_version,
            )
            by_label[message_key] = label
            write_jsonl(self.labels_path, list(by_label.values()))
            return label
