"""Label postings by hand in any chat assistant, then import its answers into the same plan.

`export` writes ready-to-paste batches of still-unlabelled postings. You paste each batch into a
chat, save the reply, and `import` validates it and stores the labels exactly like the API path:
spans are located locally from the exact surfaces, never taken from the chat. Silver labels stay
training-only; the plan already excludes every evaluation sample.
"""

import argparse
import json
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any, get_args

from pydantic import ValidationError

from skillgap.market.corpus import PostingRecord, iter_corpus_records, verified_corpus_manifest
from skillgap.market.silver_labels import (
    SYSTEM_PROMPT,
    LabelOut,
    MentionCategory,
    MentionOut,
    RoleCategory,
    _append,
    _read_rows,
    build_label_row,
)

CHAT_DIR = "chat"
MANUAL_PROVIDER = "chat_manual"
DEFAULT_PER_BATCH = 4
MAX_BATCH_CHARS = 24_000
RESPONSE_SUFFIXES = (".json", ".txt", ".md")

REPLY_FORMAT = """Reply with ONE JSON object and nothing else, inside a ```json code block, in \
exactly this shape. Include one entry in "results" for EVERY posting below, using its id.

```json
{"results": [
  {"id": "P1", "role_category": "software_engineering", "role_reason": "Builds backend services.",
   "mentions": [{"surface": "Python", "category": "programming_language"}]}
]}
```

role_category must be one of: %s.
Each mention's category must be one of: %s.
Copy each surface EXACTLY as written in the posting (same spelling, case and punctuation).
Do not add any text before or after the JSON block."""


def _clean(value: object) -> str:
    return re.sub(r"[\s-]+", "_", str(value).strip().lower())


def chat_prompt(postings: list[tuple[str, PostingRecord]]) -> str:
    """A self-contained message: instructions, reply format, then the numbered postings."""
    blocks = "\n\n".join(
        f'<posting id="{label}">\n<title>{posting.title}</title>\n<description>\n'
        f"{posting.description_text}\n</description>\n</posting>"
        for label, posting in postings
    )
    return (
        SYSTEM_PROMPT
        + "\n\n"
        + REPLY_FORMAT % (", ".join(get_args(RoleCategory)), ", ".join(get_args(MentionCategory)))
        + "\n\n=== POSTINGS ===\n\n"
        + blocks
        + "\n"
    )


def _plan(run_dir: Path) -> dict[str, Any]:
    plan: dict[str, Any] = json.loads((run_dir / "plan.json").read_text(encoding="utf-8"))
    return plan


def _postings_by_key(
    corpus: Path, plan: dict[str, Any], keys: Iterable[str]
) -> dict[str, PostingRecord]:
    manifest = verified_corpus_manifest(corpus)
    if manifest["corpus_id"] != plan["corpus_id"]:
        raise ValueError("This plan belongs to another corpus")
    wanted = set(keys)
    return {
        posting.posting_key: posting
        for posting in iter_corpus_records(corpus, manifest)
        if posting.posting_key in wanted
    }


def export_chat_batches(
    corpus: Path,
    run_dir: Path,
    *,
    per_batch: int = DEFAULT_PER_BATCH,
    limit: int | None = None,
    again: bool = False,
) -> dict[str, Any]:
    """Write pasteable batches of postings that have no label yet."""
    if not 1 <= per_batch <= 10:
        raise ValueError("Choose 1-10 postings per batch")
    plan = _plan(run_dir)
    done = {row["posting_key"] for row in _read_rows(run_dir / "labels.jsonl")}
    chat = run_dir / CHAT_DIR
    chat.mkdir(exist_ok=True)
    exported: set[str] = set()
    existing = sorted(chat.glob("batch-*.mapping.json"))
    for mapping_path in existing:
        mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
        exported |= set(mapping["postings"].values())
    pending = [
        key for key in plan["posting_keys"]
        if key not in done and (again or key not in exported)
    ]
    if limit is not None:
        pending = pending[:limit]
    postings = _postings_by_key(corpus, plan, pending)
    batches: list[list[tuple[str, PostingRecord]]] = []
    current: list[tuple[str, PostingRecord]] = []
    size = 0
    for key in pending:
        posting = postings[key]
        length = len(posting.description_text)
        if current and (len(current) >= per_batch or size + length > MAX_BATCH_CHARS):
            batches.append(current)
            current, size = [], 0
        current.append((f"P{len(current) + 1}", posting))
        size += length
    if current:
        batches.append(current)
    first = len(existing) + 1
    written = []
    for offset, batch in enumerate(batches):
        stem = f"batch-{first + offset:03d}"
        (chat / f"{stem}.md").write_text(chat_prompt(batch), encoding="utf-8")
        (chat / f"{stem}.mapping.json").write_text(json.dumps({
            "postings": {label: posting.posting_key for label, posting in batch},
            "text_sha256": {label: posting.text_sha256 for label, posting in batch},
        }, indent=2) + "\n", encoding="utf-8")
        written.append(f"{stem}.md")
    return {
        "run_dir": str(run_dir),
        "plan_postings": len(plan["posting_keys"]),
        "already_labelled": len(done),
        "exported_now": len(pending),
        "batches": written,
        "folder": str(chat),
        "next": (
            f"Paste each batch file into a chat, save its reply as "
            f"{CHAT_DIR}/batch-NNN.response.txt, then run the import command."
        ) if written else "Nothing left to export.",
    }


def extract_results(text: str) -> list[dict[str, Any]]:
    """Find the JSON in a chat reply, tolerating code fences and surrounding commentary."""
    candidates = [text.strip()]
    candidates += re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.S | re.I)
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start:end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            return [item for item in data["results"] if isinstance(item, dict)]
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict) and "id" in data:
            return [data]
    raise ValueError("No JSON results found in this reply")


def parse_result(item: dict[str, Any]) -> LabelOut:
    """Validate one posting's answer; unknown mention categories become other_technical."""
    categories = set(get_args(MentionCategory))
    mentions = []
    for mention in item.get("mentions") or []:
        surface = str(mention.get("surface", "")).strip() if isinstance(mention, dict) else ""
        if not surface:
            continue
        category = _clean(mention.get("category", ""))
        mentions.append(MentionOut.model_validate({
            "surface": surface,
            "category": category if category in categories else "other_technical",
        }))
    return LabelOut.model_validate({
        "role_category": _clean(item.get("role_category", "")),
        "role_reason": str(item.get("role_reason", "")).strip()[:300],
        "mentions": mentions[:200],
    })


def import_chat_responses(corpus: Path, run_dir: Path, *, model_name: str) -> dict[str, Any]:
    """Validate saved replies and store their labels; safe to run again."""
    if not model_name.strip():
        raise ValueError("Say which chat model produced the labels (for example 'ChatGPT')")
    plan = _plan(run_dir)
    chat = run_dir / CHAT_DIR
    labels_path = run_dir / "labels.jsonl"
    done = {row["posting_key"] for row in _read_rows(labels_path)}
    responses = sorted(
        path for path in chat.glob("batch-*.response.*") if path.suffix in RESPONSE_SUFFIXES
    )
    parsed_by_batch: dict[str, dict[str, LabelOut]] = {}
    problems: list[str] = []
    needed: dict[str, str] = {}
    for path in responses:
        stem = path.name.split(".")[0]
        mapping_path = chat / f"{stem}.mapping.json"
        if not mapping_path.exists():
            problems.append(f"{path.name}: no matching export; do not rename batch files")
            continue
        mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
        try:
            results = extract_results(path.read_text(encoding="utf-8"))
        except ValueError as error:
            problems.append(f"{path.name}: {error}")
            continue
        parsed: dict[str, LabelOut] = {}
        seen: set[str] = set()
        for item in results:
            label = str(item.get("id", "")).strip()
            if label not in mapping["postings"]:
                problems.append(f"{path.name}: unknown id {label!r}")
                continue
            seen.add(label)
            try:
                parsed[label] = parse_result(item)
            except (ValidationError, ValueError) as error:
                problems.append(f"{path.name} {label}: {type(error).__name__}, ask again")
                continue
            needed[label + "@" + stem] = mapping["postings"][label]
        problems += [
            f"{path.name} {label}: missing from the reply"
            for label in mapping["postings"] if label not in seen
        ]
        parsed_by_batch[stem] = parsed
    keys = {key for key in needed.values() if key not in done}
    postings = _postings_by_key(corpus, plan, keys) if keys else {}
    imported = 0
    skipped_existing = 0
    for stem, parsed in parsed_by_batch.items():
        mapping = json.loads((chat / f"{stem}.mapping.json").read_text(encoding="utf-8"))
        for label, label_out in parsed.items():
            key = mapping["postings"][label]
            if key in done:
                skipped_existing += 1
                continue
            posting = postings[key]
            if posting.text_sha256 != mapping["text_sha256"][label]:
                problems.append(f"{stem} {label}: posting text changed since export")
                continue
            _append(labels_path, build_label_row(
                posting, label_out, provider=MANUAL_PROVIDER, model=model_name.strip(),
                request_id=None,
                usage={"input_tokens": 0, "output_tokens": 0,
                       "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
            ))
            done.add(key)
            imported += 1
    remaining = [key for key in plan["posting_keys"] if key not in done]
    return {
        "responses_read": len(responses),
        "imported": imported,
        "already_labelled_skipped": skipped_existing,
        "problems": problems,
        "labelled": len(done),
        "plan_postings": len(plan["posting_keys"]),
        "remaining": len(remaining),
        "next": (
            "All postings are labelled. Rerun the normal `make silver-label ... SEND=1` command "
            "once; it will find nothing to send and write the final manifest."
            if not remaining else
            "Export again with --again to retry postings that had problems, or continue."
        ),
        "by_role": dict(Counter(
            row["role_category"] for row in _read_rows(labels_path)
            if row["provider"] == MANUAL_PROVIDER
        )),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("export", "import"):
        command = sub.add_parser(name)
        command.add_argument("--corpus", required=True, type=Path)
        command.add_argument("--run-dir", required=True, type=Path)
    exporter = sub.choices["export"]
    exporter.add_argument("--per-batch", type=int, default=DEFAULT_PER_BATCH)
    exporter.add_argument("--limit", type=int)
    exporter.add_argument("--again", action="store_true")
    sub.choices["import"].add_argument("--model-name", required=True)
    args = parser.parse_args()
    if args.command == "export":
        result = export_chat_batches(
            args.corpus, args.run_dir, per_batch=args.per_batch, limit=args.limit,
            again=args.again,
        )
    else:
        result = import_chat_responses(args.corpus, args.run_dir, model_name=args.model_name)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
