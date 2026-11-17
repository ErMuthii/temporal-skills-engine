"""Private, aggregate-only audit of layout cues in sampled job-alert emails."""

from __future__ import annotations

import re
from collections import Counter
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from skillgap.annotation.io import read_jsonl, write_json
from skillgap.annotation.models import SampleItem
from skillgap.ingestion.email.extractor import extract_staged_alert
from skillgap.ingestion.email.mbox_reader import RawMboxMessage, iter_messages
from skillgap.preprocessing.models import StagedEmailAlertInput
from skillgap.preprocessing.vacancy_splitter import (
    LABELLED_HEADING_PATTERN,
    NUMBERED_HEADING_PATTERN,
)


class _TagCounter(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: Counter[str] = Counter()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "table"}:
            self.tags[tag] += 1


def _text_cues(alert: StagedEmailAlertInput) -> dict[str, bool]:
    lines = [line.strip() for line in alert.text.splitlines() if line.strip()]
    numbered = sum(bool(NUMBERED_HEADING_PATTERN.match(line)) for line in lines)
    labelled = sum(bool(LABELLED_HEADING_PATTERN.match(line)) for line in lines)
    uppercase = sum(
        3 <= len(line) <= 100 and line.isupper() and any(c.isalpha() for c in line)
        for line in lines
    )
    bullets = sum(bool(re.match(r"^(?:[-*•]\s+|\d{1,2}[.)]\s+)", line)) for line in lines)
    separators = sum(bool(re.fullmatch(r"[-_=]{3,}", line)) for line in lines)
    markdown = sum(bool(re.match(r"^(?:#{1,6}\s+|\*\*.+\*\*$)", line)) for line in lines)
    return {
        "two_or_more_numbered_lines": numbered >= 2,
        "two_or_more_labelled_lines": labelled >= 2,
        "two_or_more_uppercase_short_lines": uppercase >= 2,
        "has_bullet_lines": bullets > 0,
        "has_separator_lines": separators > 0,
        "has_markdown_heading_lines": markdown > 0,
        "has_multiple_links": len(alert.links) >= 2,
        "over_2000_text_characters": len(alert.text) > 2000,
    }


def _mime_cues(raw: RawMboxMessage) -> dict[str, bool]:
    message = BytesParser(policy=policy.default).parsebytes(raw.content)
    parts = list(message.walk()) if message.is_multipart() else [message]
    body_parts = [part for part in parts if part.get_content_disposition() != "attachment"]
    plain = any(part.get_content_type() == "text/plain" for part in body_parts)
    html_parts = [part for part in body_parts if part.get_content_type() == "text/html"]
    tags: Counter[str] = Counter()
    for part in html_parts:
        try:
            content = part.get_content()
        except (LookupError, UnicodeDecodeError):
            content = ""
        if isinstance(content, str):
            parser = _TagCounter()
            parser.feed(content)
            tags.update(parser.tags)
    return {
        "has_plain_part": plain,
        "has_html_part": bool(html_parts),
        "has_plain_and_html": plain and bool(html_parts),
        "has_attachment": any(part.get_content_disposition() == "attachment" for part in parts),
        "html_has_heading_tags": any(tags[f"h{number}"] for number in range(1, 7)),
        "html_has_multiple_list_items": tags["li"] >= 2,
        "html_has_multiple_table_rows": tags["tr"] >= 2,
    }


def _add_cues(group: dict[str, Any], cues: dict[str, bool]) -> None:
    group["messages"] += 1
    for name, present in cues.items():
        group["feature_presence"][name] += int(present)


def audit_formats(
    alerts_path: Path,
    sample_path: Path,
    output_path: Path,
    *,
    mbox_path: Path | None = None,
) -> dict[str, object]:
    """Count structural cues for the fixed sample; never export content or addresses."""

    source_paths = {alerts_path.resolve(), sample_path.resolve()}
    if mbox_path is not None:
        source_paths.add(mbox_path.resolve())
    if output_path.resolve() in source_paths:
        raise ValueError("Audit output must differ from source files")
    sample = read_jsonl(sample_path, SampleItem)
    if not sample or len({item.message_key for item in sample}) != len(sample):
        raise ValueError("Sample must be non-empty and contain unique message keys")
    alerts = {alert.message_key: alert for alert in read_jsonl(alerts_path, StagedEmailAlertInput)}
    groups: dict[str, dict[str, Any]] = {
        name: {"messages": 0, "feature_presence": Counter()}
        for name in ("fallback", "explicit_multi", "explicit_single")
    }
    mime_groups: dict[str, dict[str, Any]] = {
        name: {"messages": 0, "feature_presence": Counter()} for name in groups
    }
    for item in sample:
        alert = alerts.get(item.message_key)
        if alert is None or alert.content_hash != item.source_content_hash:
            raise ValueError("Sample source is missing or changed; regenerate the sample")
        _add_cues(groups[item.stratum], _text_cues(alert))

    if mbox_path is not None:
        selected_by_index = {item.source_message_index: item for item in sample}
        if len(selected_by_index) != len(sample):
            raise ValueError("Sample contains duplicate source message indices")
        seen: set[int] = set()
        for raw in iter_messages(mbox_path):
            selected_item = selected_by_index.get(raw.index)
            if selected_item is None:
                continue
            if raw.truncated:
                raise ValueError("A sampled source message exceeds the MIME audit size limit")
            extracted = extract_staged_alert(raw)
            if (
                extracted.message_key != selected_item.message_key
                or extracted.content_hash != selected_item.source_content_hash
            ):
                raise ValueError("MBOX does not match the sampled staged alerts")
            _add_cues(mime_groups[selected_item.stratum], _mime_cues(raw))
            seen.add(raw.index)
        if len(seen) != len(sample):
            raise ValueError("MBOX is missing one or more sampled source messages")

    report: dict[str, object] = {
        "schema_version": "format-audit/v1",
        "scope": (
            "Fixed review sample only; cue counts are not vacancy counts or population estimates."
        ),
        "sampled_messages": len(sample),
        "staged_text_by_stratum": groups,
        "original_mime_by_stratum": mime_groups if mbox_path is not None else None,
    }
    write_json(output_path, report)
    return report
