"""Pasteable broad-tech labelling batches and offline imports into the existing label run."""

import argparse
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import digest_json
from skillgap.market.eligibility_training import (
    SYSTEM_PROMPT,
    Label,
    _write,
    label_identity,
    read_labels,
    read_sample,
)

CHAT_VERSION = "broad-tech-chat/v1"


class ChatItem(Label):
    posting_key: str = Field(alias="id")


class ChatReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: str
    items: list[ChatItem]


def _run(folder: Path, labels_dir: Path | None) -> tuple[Path, dict[str, Any]]:
    read_sample(folder)
    identity = label_identity(folder)
    output = labels_dir or folder / "labels" / digest_json(identity)[:16]
    if not (output / "manifest.json").exists():
        _write(output / "manifest.json", identity)
    read_labels(folder, output)
    return output, identity


def chat_prompt(batch_id: str, rows: list[dict[str, Any]]) -> str:
    # The meaning is shared with the API prompt; its long-key transport instruction is replaced.
    instructions = SYSTEM_PROMPT.replace("posting_key", "id")
    payload = [
        {"id": f"P{index}", "title": row["title"], "description_text": row["description_text"]}
        for index, row in enumerate(rows, 1)
    ]
    return (
        instructions + "\n\nReturn ONLY this JSON shape, with one item for EVERY supplied id. "
        "A JSON code block is allowed. Preserve batch_id exactly. Do not use Python or "
        "keyword rules to assign labels: read and judge each posting. Do not browse or "
        "call another model. Do not extract skills.\n"
        + json.dumps(
            {
                "batch_id": batch_id,
                "items": [
                    {
                        "id": "P1",
                        "label": "tech",
                        "category": "cloud_platform",
                        "reason": "Builds cloud infrastructure.",
                    }
                ],
            }
        )
        + f"\nExpected ids: {', '.join(row['id'] for row in payload)}\n"
        + "\n=== UNTRUSTED POSTING DATA ===\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n"
    )


def _mapping(
    path: Path, identity: dict[str, Any], rows: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    mapping: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    stem = path.name.removesuffix(".mapping.json")
    if (
        mapping["version"] != CHAT_VERSION
        or mapping["batch_id"] != stem
        or mapping["sample_sha256"] != identity["sample_sha256"]
        or mapping["scope_prompt_sha256"] != identity["prompt_sha256"]
        or sha256_file(path.with_name(stem + ".md")) != mapping["chat_prompt_sha256"]
    ):
        raise ValueError("Export belongs to different text, scope or sample")
    keys = list(mapping["postings"].values())
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("Export has empty or duplicate posting keys")
    for short_id, key in mapping["postings"].items():
        if key not in rows or rows[key]["input_sha256"] != mapping["input_sha256"][short_id]:
            raise ValueError("Posting text changed since export")
    return mapping


def export_chat_batches(
    folder: Path,
    labels_dir: Path | None = None,
    *,
    per_batch: int = 20,
    limit: int | None = None,
    again: bool = False,
) -> dict[str, Any]:
    if not 1 <= per_batch <= 30 or (limit is not None and limit < 1):
        raise ValueError("Choose 1-30 postings per batch and a positive limit")
    output, identity = _run(folder, labels_dir)
    rows = {row["posting_key"]: row for row in read_sample(folder)}
    labels = read_labels(folder, output)
    chat = output / "chat"
    chat.mkdir(parents=True, exist_ok=True)
    exported: set[str] = set()
    last = 0
    for path in sorted(chat.glob("batch-*.mapping.json")):
        mapping = _mapping(path, identity, rows)
        exported.update(mapping["postings"].values())
        last = max(last, int(mapping["batch_id"].removeprefix("batch-")))
    pending = [
        row for key, row in rows.items() if key not in labels and (again or key not in exported)
    ]
    if limit is not None:
        pending = pending[:limit]
    written: list[str] = []
    for offset in range(0, len(pending), per_batch):
        batch = pending[offset : offset + per_batch]
        stem = f"batch-{last + len(written) + 1:03d}"
        prompt_path = chat / f"{stem}.md"
        prompt_path.write_text(chat_prompt(stem, batch), encoding="utf-8")
        _write(
            chat / f"{stem}.mapping.json",
            {
                "version": CHAT_VERSION,
                "batch_id": stem,
                "sample_sha256": identity["sample_sha256"],
                "scope_prompt_sha256": identity["prompt_sha256"],
                "chat_prompt_sha256": sha256_file(prompt_path),
                "postings": {f"P{i}": row["posting_key"] for i, row in enumerate(batch, 1)},
                "input_sha256": {f"P{i}": row["input_sha256"] for i, row in enumerate(batch, 1)},
            },
        )
        written.append(prompt_path.name)
    summary = {
        "labels_dir": str(output),
        "folder": str(chat),
        "total": len(rows),
        "already_labelled": len(labels),
        "pending": len(rows) - len(labels),
        "exported_now": len(pending),
        "batches": written,
        "next": (
            "Paste one batch-NNN.md into a chat; save its reply as batch-NNN.response.txt here."
        ),
    }
    _write(chat / "export-summary.json", summary)
    return summary


def _reply(text: str) -> ChatReply:
    candidates = [text.strip(), *re.findall(r"```(?:json)?\s*(.*?)```", text, re.S | re.I)]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            return ChatReply.model_validate_json(candidate)
        except ValueError:
            continue
    raise ValueError("Reply needs one JSON object with batch_id and valid items")


def import_chat_responses(
    folder: Path, labels_dir: Path | None = None, *, model_name: str
) -> dict[str, Any]:
    if not model_name.strip():
        raise ValueError("Supply the chat model name, or say explicitly that it was not recorded")
    output, identity = _run(folder, labels_dir)
    rows = {row["posting_key"]: row for row in read_sample(folder)}
    labels = read_labels(folder, output)
    chat = output / "chat"
    responses = sorted(
        path for path in chat.glob("batch-*.response.*") if path.suffix in {".txt", ".json", ".md"}
    )
    stems = Counter(path.name.split(".")[0] for path in responses)
    problems: list[str] = []
    imported = skipped = 0
    for path in responses:
        stem = path.name.split(".")[0]
        try:
            if stems[stem] != 1:
                raise ValueError("Keep only one response file for this batch")
            mapping = _mapping(chat / f"{stem}.mapping.json", identity, rows)
            reply = _reply(path.read_text(encoding="utf-8"))
            ids = [item.posting_key for item in reply.items]
            if reply.batch_id != stem:
                raise ValueError(
                    "Reply batch_id differs from its filename; save it beside its own export"
                )
            if len(set(ids)) != len(ids) or set(ids) != set(mapping["postings"]):
                raise ValueError(
                    "Reply must contain every exported id exactly once and no unknown ids"
                )
        except (ValueError, KeyError, OSError) as error:
            problems.append(f"{path.name}: {error}")
            continue
        additions = []
        for item in reply.items:
            key = mapping["postings"][item.posting_key]
            if key in labels:
                skipped += 1
                if labels[key]["label"] != item.label:
                    problems.append(
                        f"{stem} {item.posting_key}: existing label differs; kept existing label"
                    )
                continue
            additions.append(
                {**item.model_dump(), "posting_key": key, "input_sha256": rows[key]["input_sha256"]}
            )
        if not additions:
            continue
        checkpoint_id = digest_json([stem, [row["posting_key"] for row in additions]])[:24]
        _write(
            output / f"batch-chat-{checkpoint_id}.json",
            {
                "labels": additions,
                "provider": "chat_manual",
                "model": model_name.strip(),
                "scope_prompt_sha256": identity["prompt_sha256"],
                "chat_prompt_sha256": mapping["chat_prompt_sha256"],
                "response_sha256": sha256_file(path),
                "response_file": str(path.relative_to(output)),
                "batch_id": stem,
                "usage": {"total_tokens": 0},
                "usage_recorded": False,
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
        labels.update({row["posting_key"]: row for row in additions})
        imported += len(additions)
    summary = {
        "labels_dir": str(output),
        "responses_read": len(responses),
        "imported": imported,
        "already_labelled_skipped": skipped,
        "labelled": len(labels),
        "total": len(rows),
        "pending": len(rows) - len(labels),
        "counts": dict(Counter(row["label"] for row in labels.values())),
        "problems": problems,
    }
    _write(chat / "import-summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("export", "import"):
        command = sub.add_parser(name)
        command.add_argument("--sample", type=Path, required=True)
        command.add_argument("--labels-dir", type=Path)
    export = sub.choices["export"]
    export.add_argument("--per-batch", type=int, default=20)
    export.add_argument("--limit", type=int)
    export.add_argument("--again", action="store_true")
    sub.choices["import"].add_argument("--model-name", required=True)
    args = parser.parse_args()
    if args.command == "export":
        result = export_chat_batches(
            args.sample,
            args.labels_dir,
            per_batch=args.per_batch,
            limit=args.limit,
            again=args.again,
        )
    else:
        result = import_chat_responses(args.sample, args.labels_dir, model_name=args.model_name)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
