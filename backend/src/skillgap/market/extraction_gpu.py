"""Standalone, bounded-memory GPU extraction client; no application database writes.

The journal is the durable output. Its in-memory resume index is rebuildable.
Only sealed gzip parts are eligible for remote backup. No provider credentials
are needed: model endpoints must be loopback addresses on the rented machine.
"""

import argparse
import concurrent.futures as cf
import fcntl
import gzip
import hashlib
import json
import os
import signal
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jsonschema

FIELDS = ("languages", "tools", "skills", "libraries_frameworks", "certifications")
MENTION_PRIORITY = ("languages", "libraries_frameworks", "tools", "certifications", "skills")
FAILED_OUTPUT_EXCERPT_CHARS = 12000
PUNCTUATION_EQUIVALENTS = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "‐": "-", "‑": "-", "–": "-", "—": "-", "−": "-",
})


class ExtractionValidationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def capture_failed_output(record: dict[str, Any], content: str) -> None:
    record["model_output_chars"] = len(content)
    record["model_output_sha256"] = hashlib.sha256(content.encode()).hexdigest()
    record["model_output_excerpt"] = content[:FAILED_OUTPUT_EXCERPT_CHARS]
    record["model_output_truncated"] = len(content) > FAILED_OUTPUT_EXCERPT_CHARS


def normalized_surface(text: str) -> tuple[str, list[int]]:
    """Normalize typography/spacing while retaining positions in the source."""
    chars: list[str] = []
    positions: list[int] = []
    for index, character in enumerate(text):
        for normalized in unicodedata.normalize("NFKC", character).translate(
                PUNCTUATION_EQUIVALENTS).casefold():
            if normalized.isspace():
                if chars and chars[-1] != " ":
                    chars.append(" ")
                    positions.append(index)
            else:
                chars.append(normalized)
                positions.append(index)
    if chars and chars[-1] == " ":
        chars.pop()
        positions.pop()
    return "".join(chars), positions


def source_surface(source: str, normalized_source: str, positions: list[int],
                   value: str) -> str | None:
    """Return an exact source substring, accepting only typography equivalents."""
    if value in source:
        return value
    needle, _ = normalized_surface(value.strip())
    if not needle:
        return None
    offset = normalized_source.find(needle)
    if offset < 0:
        return None
    return source[positions[offset]:positions[offset + len(needle) - 1] + 1]


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def grounded(
    value: dict[str, Any], row: dict[str, Any], schema: dict[str, Any]
) -> list[dict[str, Any]]:
    jsonschema.Draft202012Validator(schema).validate(value)
    if value["is_tech"] is not True and (
        value["role"] is not None or value["pathways"] or
        any(value[field] for field in FIELDS)
    ):
        raise ExtractionValidationError("nontech_has_extraction_fields",
                                        "Nontech/uncertain result contains extraction fields")
    source = row["title"] + "\n" + row["description_text"]
    normalized_source, positions = normalized_surface(source)
    repairs: list[dict[str, Any]] = []
    evidence = value["eligibility_evidence"]
    if evidence is not None and not evidence.strip():
        raise ExtractionValidationError("empty_eligibility_evidence",
                                        "Eligibility evidence is empty")
    if evidence is not None:
        resolved = source_surface(source, normalized_source, positions, evidence)
        if resolved is None:
            raise ExtractionValidationError("eligibility_evidence_not_in_source",
                                            "Eligibility evidence is absent from input")
        if resolved != evidence:
            value["eligibility_evidence"] = resolved
            repairs.append({"action": "restore_source_quote", "field": "eligibility_evidence",
                            "original_text": evidence, "source_text": resolved})
    seen: dict[str, str] = {}
    for field in MENTION_PRIORITY:
        cleaned = []
        for item in value[field]:
            text = item["text"]
            if not text.strip():
                repairs.append({"action": "drop_empty", "field": field})
                continue
            resolved = source_surface(source, normalized_source, positions, text)
            if resolved is None:
                repairs.append({"action": "drop_unsupported", "field": field,
                                "original_text": text})
                continue
            key = normalized_surface(resolved)[0]
            if key in seen:
                repairs.append({"action": "drop_duplicate", "field": field,
                                "original_text": text, "kept_field": seen[key]})
                continue
            if resolved != text:
                repairs.append({"action": "restore_source_surface", "field": field,
                                "original_text": text, "source_text": resolved})
                item["text"] = resolved
            seen[key] = field
            cleaned.append(item)
        value[field] = cleaned
    if value["is_tech"] is True and (not value["role"] or not value["pathways"]):
        raise ExtractionValidationError("tech_missing_role_or_pathway",
                                        "Tech result lacks role/pathway")
    return repairs


def identity(row: dict[str, Any]) -> str:
    # Include the actual complete title/description, not just a supplied hash.
    raw = json.dumps([row["posting_key"], row["title"], row["description_text"]],
                     ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


class Journal:
    def __init__(self, root: Path):
        self.root = root
        self.parts = root / "parts"
        self.parts.mkdir(parents=True, exist_ok=True)
        self.statuses: dict[str, str] = {}
        self.current = root / "current.jsonl"
        for path in sorted(self.parts.glob("*.jsonl.gz")):
            with gzip.open(path, "rt") as stream:
                for line in stream:
                    record = json.loads(line)
                    self.statuses[record["key"]] = record["status"]
        if self.current.exists():
            # Only an incomplete final write is discarded after an interruption.
            with self.current.open("r+b") as stream:
                while True:
                    offset = stream.tell()
                    binary_line = stream.readline()
                    if not binary_line:
                        break
                    if not binary_line.endswith(b"\n"):
                        stream.truncate(offset)
                        break
                    record = json.loads(binary_line)
                    self.statuses[record["key"]] = record["status"]
        self.stream = self.current.open("ab")
        self.count = 0
        self.last_seal = time.monotonic()
        self.seal()

    def append(self, record: dict[str, Any]) -> None:
        self.stream.write((json.dumps(record, ensure_ascii=False) + "\n").encode())
        self.stream.flush()
        os.fsync(self.stream.fileno())
        self.statuses[record["key"]] = record["status"]
        self.count += 1
        if self.count >= 1000 or time.monotonic() - self.last_seal >= 120:
            self.seal()

    def seal(self) -> None:
        self.stream.flush()
        if not self.current.stat().st_size:
            return
        name = f"part-{time.time_ns():020d}.jsonl.gz"
        temporary = self.parts / (name + ".tmp")
        with self.current.open("rb") as source, gzip.open(temporary, "wb") as target:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                target.write(block)
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        temporary.replace(self.parts / name)
        # A crash before truncation can duplicate records; resume and merge key
        # records by identity, so it cannot duplicate the downstream cohort.
        self.stream.close()
        self.stream = self.current.open("wb")
        self.count = 0
        self.last_seal = time.monotonic()

    def close(self) -> None:
        self.seal()
        self.stream.close()


def infer(endpoint: str, row: dict[str, Any], ordinal: int, prompt: str, schema: dict[str, Any],
          max_tokens: int, run_id: str, model: str, engine: str = "llama.cpp") -> dict[str, Any]:
    record = {"key": identity(row), "run_id": run_id, "ordinal": ordinal,
              "source": {k: v for k, v in row.items() if k != "description_text"},
              "endpoint": endpoint, "max_tokens": max_tokens,
              "completed_at": None, "status": "failed"}
    payload = {"model": model, "temperature": 0, "max_tokens": max_tokens,
               "stream": False, "chat_template_kwargs": {"enable_thinking": False},
               "messages": [{"role": "system", "content": prompt},
                            {"role": "user", "content": json.dumps(
                                {"title": row["title"],
                                 "description": row["description_text"]},
                                ensure_ascii=False, separators=(",", ":"))}],
               "response_format": {"type": "json_object", "schema": schema}}
    if engine == "vllm":
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "job_extraction", "strict": True, "schema": schema},
        }
    for attempt in range(3):
        content = None
        try:
            request = urllib.request.Request(endpoint + "/v1/chat/completions",
                                             data=json.dumps(payload).encode(),
                                             headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=300) as response:
                body = json.load(response)
            choice = body["choices"][0]
            record["usage"] = body.get("usage", {})
            record["finish_reason"] = choice.get("finish_reason")
            content = choice["message"]["content"] or ""
            if choice.get("finish_reason") != "stop":
                record.update(status="output_limit", error_code="output_limit",
                              error="Incomplete response; not accepted")
                capture_failed_output(record, content)
                break
            value = json.loads(content)
            repairs = grounded(value, row, schema)
            record.update(status="ok", extraction=value)
            if repairs:
                record["repairs"] = repairs
                record["model_output_sha256"] = hashlib.sha256(content.encode()).hexdigest()
            break
        except urllib.error.HTTPError as exc:
            message = exc.read().decode(errors="replace")[:1500]
            record["error"] = f"HTTP {exc.code}: {message}"
            if exc.code == 400 and any(x in message.lower() for x in
                                      ("context", "too long", "exceed")):
                record["status"] = "deferred_context"
                break
            if exc.code not in (408, 429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            record["error"] = str(exc)
            record["status"] = "transport_error"
        except (ValueError, KeyError, IndexError, jsonschema.ValidationError) as exc:
            record["error"] = str(exc)[:1500]
            if isinstance(exc, ExtractionValidationError):
                record["error_code"] = exc.code
            elif isinstance(exc, json.JSONDecodeError):
                record["error_code"] = "invalid_json"
            elif isinstance(exc, jsonschema.ValidationError):
                record["error_code"] = "schema_validation"
            else:
                record["error_code"] = "invalid_response"
            if content is not None:
                capture_failed_output(record, content)
            break
        if attempt < 2:
            time.sleep(2 ** attempt)
    # Standalone deployment supports Ubuntu 22.04's Python 3.10.
    record["completed_at"] = datetime.now(timezone.utc).isoformat()  # noqa: UP017
    return record


def run(args: argparse.Namespace) -> None:
    args.output.mkdir(parents=True, exist_ok=True)
    lock = (args.output / ".lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    for endpoint in args.endpoints:
        if urllib.parse.urlparse(endpoint).hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("Only local GPU endpoints are allowed")
    package = json.loads((args.package / "package.json").read_text())
    engine = package.get("engine", "llama.cpp")
    if engine not in ("llama.cpp", "vllm"):
        raise ValueError("Unsupported inference engine")
    if digest(args.input) != package["input_sha256"]:
        raise ValueError("Input archive checksum does not match package")
    prompt = (args.package / "system-prompt.txt").read_text()
    schema = json.loads((args.package / "job-extraction.schema.json").read_text())
    signature = {"input_sha256": package["input_sha256"], "model": package["model"],
                 "engine": engine, "engine_revision": package["engine_revision"],
                 "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                 "schema_sha256": digest(args.package / "job-extraction.schema.json"),
                 "temperature": 0, "thinking": False,
                 "runner_sha256": digest(Path(__file__))}
    run_id = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
    manifest = args.output / "run-manifest.json"
    if manifest.exists():
        if json.loads(manifest.read_text())["run_id"] != run_id:
            raise ValueError("Model/prompt/input/code changed: use a different output directory")
    else:
        atomic_json(manifest, {"run_id": run_id, **signature, "package": package})
    for endpoint in args.endpoints:
        with urllib.request.urlopen(endpoint + "/health", timeout=15) as response:
            # vLLM returns an empty HTTP 200 body; llama.cpp returns JSON.
            if engine == "llama.cpp" and json.load(response).get("status") != "ok":
                raise RuntimeError("GPU model server is not ready")
    journal = Journal(args.output)
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    started = time.monotonic()
    deadline = started + args.max_hours * 3600
    completed = 0
    successful = 0
    completion_tokens = 0
    prompt_tokens = 0
    submitted = 0
    exhausted = False
    transport_failures = 0
    recent = []
    def report() -> None:
        elapsed = time.monotonic() - started
        counts = dict(Counter(journal.statuses.values()))
        speed = successful / elapsed if elapsed else 0
        output_speed = completion_tokens / elapsed if elapsed else 0
        remaining = package["input_rows"] - counts.get("ok", 0)
        data = {"run_id": run_id, "elapsed_hours": elapsed / 3600,
                "session_completed": completed, "session_successful": successful,
                "unique_status_counts": counts, "successful_postings_per_second": speed,
                "completion_tokens": completion_tokens,
                "prompt_tokens": prompt_tokens,
                "completion_tokens_per_second": output_speed,
                "remaining_not_successful": remaining,
                "eta_hours_at_session_rate": remaining / speed / 3600 if speed else None,
                "session_rental_estimate_usd": elapsed / 3600 * args.hourly_rate,
                "price_excludes": "setup, earlier sessions, storage, bandwidth, tax",
                "input_scan_exhausted": exhausted, "stop_requested": stop.is_set(),
                "all_rows_successful": counts.get("ok", 0) == package["input_rows"]}
        atomic_json(args.output / "progress.json", data)
        print(json.dumps(data), flush=True)
    with gzip.open(args.input, "rt") as source, cf.ThreadPoolExecutor(
            max_workers=len(args.endpoints) * args.concurrency) as pool:
        rows = enumerate(source)
        def next_row() -> tuple[int, dict[str, Any]] | None:
            nonlocal submitted, exhausted
            for ordinal, line in rows:
                if (stop.is_set() or time.monotonic() >= deadline
                        or (args.package / "STOP").exists()):
                    stop.set()
                    return None
                if args.limit and submitted >= args.limit:
                    return None
                row = json.loads(line)
                status = journal.statuses.get(identity(row))
                if status == "ok" or (status is not None and not args.retry_failures):
                    continue
                submitted += 1
                return ordinal, row
            exhausted = True
            return None
        pending = {}
        def submit(endpoint: str) -> None:
            item = next_row()
            if item is not None:
                ordinal, row = item
                future = pool.submit(infer, endpoint, row, ordinal, prompt, schema,
                                     args.max_tokens, run_id, "job-extractor", engine)
                pending[future] = endpoint
        try:
            for endpoint in args.endpoints:
                for _ in range(args.concurrency):
                    submit(endpoint)
            report()
            last_report = time.monotonic()
            while pending:
                done, _ = cf.wait(pending, timeout=5, return_when=cf.FIRST_COMPLETED)
                if time.monotonic() >= deadline or (args.package / "STOP").exists():
                    stop.set()
                for future in done:
                    endpoint = pending.pop(future)
                    record = future.result()
                    journal.append(record)
                    completed += 1
                    successful += record["status"] == "ok"
                    usage = record.get("usage") or {}
                    completion_tokens += usage.get("completion_tokens") or 0
                    prompt_tokens += usage.get("prompt_tokens") or 0
                    transport_failures = (transport_failures + 1
                                          if record["status"] == "transport_error" else 0)
                    recent.append(record["status"] == "ok")
                    recent[:] = recent[-50:]
                    if transport_failures >= 8 or (len(recent) == 50 and sum(recent) < 25):
                        stop.set()
                    if not stop.is_set():
                        submit(endpoint)
                if time.monotonic() - last_report >= 30:
                    journal.seal()
                    report()
                    last_report = time.monotonic()
        finally:
            journal.close()
            report()
            lock.close()


def merge(output: Path, destination: Path) -> None:
    """Emit each successfully extracted input once; never count failures as nontech."""
    if destination.exists():
        raise ValueError("Destination already exists")
    seen = set()
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    with gzip.open(temporary, "wt") as target:
        for path in sorted((output / "parts").glob("*.jsonl.gz")):
            with gzip.open(path, "rt") as source:
                for line in source:
                    row = json.loads(line)
                    if row["status"] == "ok" and row["key"] not in seen:
                        seen.add(row["key"])
                        target.write(line)
    temporary.replace(destination)
    print(json.dumps({"merged_successes": len(seen), "path": str(destination)}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    worker = sub.add_parser("run")
    worker.add_argument("--input", type=Path, default=Path("input/retained.jsonl.gz"))
    worker.add_argument("--package", type=Path, default=Path("."))
    worker.add_argument("--output", type=Path, default=Path("output"))
    worker.add_argument("--endpoints", nargs="+", default=["http://127.0.0.1:8000",
                                                          "http://127.0.0.1:8001"])
    worker.add_argument("--concurrency", type=int, default=8)
    worker.add_argument("--max-tokens", type=int, default=2048)
    worker.add_argument("--max-hours", type=float, default=1)
    worker.add_argument("--hourly-rate", type=float, default=0.378)
    worker.add_argument("--limit", type=int, default=1000)
    worker.add_argument("--retry-failures", action="store_true")
    merger = sub.add_parser("merge")
    merger.add_argument("--output", type=Path, default=Path("output"))
    merger.add_argument("--destination", type=Path, default=Path("output/successes.jsonl.gz"))
    args = parser.parse_args()
    if args.command == "run":
        if min(args.concurrency, args.max_tokens, args.max_hours, args.hourly_rate) <= 0:
            parser.error("Concurrency, token limit, hours and rate must be positive")
        if args.limit < 0:
            parser.error("Limit cannot be negative")
        run(args)
    else:
        merge(args.output, args.destination)


if __name__ == "__main__":
    main()
