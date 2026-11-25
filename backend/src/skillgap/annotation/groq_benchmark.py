"""Opt-in Groq predictions for a frozen, private boundary benchmark."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from skillgap.annotation.boundary_benchmark import (
    BenchmarkEmail,
    JobSpan,
    Prediction,
    _load,
    _validate_prediction,
)
from skillgap.ingestion.manifest import sha256_file

MODEL = "openai/gpt-oss-120b"
ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
REPO_ROOT = Path(__file__).resolve().parents[4]
ADAPTER_VERSION = "groq-boundary/v2"
MAX_COMPLETION_TOKENS = 3072
OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "jobs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"},
                    "title": {"type": "string"},
                },
                "required": ["start_line", "end_line", "title"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["jobs"],
    "additionalProperties": False,
}


class GroqCredentials(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )
    groq_api_key: SecretStr | None = None


class GroqHTTPFailure(Exception):
    def __init__(
        self, status: int, retry_after: float | None = None, code: str | None = None
    ) -> None:
        self.status = status
        self.retry_after = retry_after
        self.code = code
        super().__init__(f"Groq returned HTTP {status}")


type RequestFn = Callable[[dict[str, Any], str], dict[str, Any]]


def _request(payload: dict[str, Any], api_key: str, *, timeout: float = 90) -> dict[str, Any]:
    try:
        response = httpx.post(
            ENDPOINT,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=timeout,
        )
    except httpx.RequestError as error:
        raise OSError("Groq request failed before receiving a response") from error
    raw = response.content
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("Groq response exceeded the 2 MiB limit")
    if response.is_error:
        try:
            retry_after = float(response.headers.get("Retry-After", ""))
        except ValueError:
            retry_after = None
        code = None
        if "application/json" in response.headers.get("content-type", ""):
            try:
                error_payload = response.json().get("error", {})
                candidate = error_payload.get("code")
                if isinstance(candidate, str) and re.fullmatch(r"[\w-]{1,64}", candidate):
                    code = candidate
            except (ValueError, AttributeError):
                pass
        elif b"error code: 1010" in raw.lower():
            code = "cloudflare_1010"
        raise GroqHTTPFailure(response.status_code, retry_after, code)
    try:
        result = json.loads(raw)
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError("Groq returned invalid JSON") from error
    if not isinstance(result, dict):
        raise ValueError("Groq returned a non-object response")
    return result


def _payload(prompt: str, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": row["numbered_text"],
            },
        ],
        "temperature": 0,
        "reasoning_effort": "low",
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "job_boundaries", "strict": True, "schema": OUTPUT_SCHEMA},
        },
    }


def _failed(email: BenchmarkEmail, status: Literal["error", "truncated", "invalid"]) -> Prediction:
    return Prediction(
        message_key=email.message_key,
        source_content_hash=email.source_content_hash,
        status=status,
        jobs=[],
        review_flags=[],
    )


def _prediction(response: dict[str, Any], email: BenchmarkEmail) -> tuple[Prediction, str | None]:
    try:
        choice = response["choices"][0]
        if choice.get("finish_reason") == "length":
            return _failed(email, "truncated"), "completion_limit"
        content = choice["message"]["content"]
        if not isinstance(content, str):
            return _failed(email, "invalid"), "missing_content"
        provider = json.loads(content)
        if not isinstance(provider, dict) or set(provider) != {"jobs"}:
            return _failed(email, "invalid"), "invalid_provider_response"
        jobs = provider["jobs"]
        if not isinstance(jobs, list):
            return _failed(email, "invalid"), "invalid_provider_response"
        spans = []
        for job in jobs:
            if not isinstance(job, dict) or set(job) != {"start_line", "end_line", "title"}:
                return _failed(email, "invalid"), "invalid_provider_response"
            spans.append(JobSpan.model_validate({**job, "company": None, "company_line": None}))
        prediction = Prediction(
            message_key=email.message_key,
            source_content_hash=email.source_content_hash,
            status="success",
            jobs=spans,
            review_flags=[],
        )
        reason = _validate_prediction(prediction, email)
        if reason:
            return _failed(email, "invalid"), reason
        return prediction, None
    except (IndexError, KeyError, TypeError, ValidationError, ValueError):
        return _failed(email, "invalid"), "invalid_provider_response"


def _write_private(path: Path, rows: list[Prediction], metadata: dict[str, Any]) -> None:
    """Publish both outputs without replacing a prior run."""
    if path.exists() or path.with_suffix(".metadata.json").exists():
        raise ValueError("Output already exists; choose a new path")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: list[Path] = []
    published: list[Path] = []
    try:
        for target, data in (
            (path, "".join(row.model_dump_json() + "\n" for row in rows)),
            (path.with_suffix(".metadata.json"), json.dumps(metadata, indent=2) + "\n"),
        ):
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, delete=False
            ) as stream:
                temporary.append(Path(stream.name))
                stream.write(data)
            os.link(temporary[-1], target)
            published.append(target)
    except BaseException:
        for item in published:
            item.unlink(missing_ok=True)
        raise
    finally:
        for item in temporary:
            item.unlink(missing_ok=True)


def run_groq_benchmark(
    directory: Path,
    *,
    cohort: Literal["calibration", "comparison"] = "calibration",
    send: bool = False,
    output: Path | None = None,
    api_key: str | None = None,
    request_fn: RequestFn = _request,
    sleep_fn: Callable[[float], None] = time.sleep,
    interval_seconds: float = 65,
    max_input_chars: int = 18_000,
) -> dict[str, Any]:
    """Preflight by default; only --send can transmit numbered requests."""
    if cohort not in {"calibration", "comparison"}:
        raise ValueError("Unsupported benchmark cohort")
    if interval_seconds < 0 or max_input_chars < 1:
        raise ValueError("Interval and input limit must be non-negative")
    manifest, emails, _ = _load(directory)
    request_name = f"{cohort}-requests.json"
    data = json.loads((directory / request_name).read_text(encoding="utf-8"))
    rows = data.get("requests")
    if not isinstance(rows, list):
        raise ValueError("Invalid benchmark request file")
    source = {email.message_key: email for email in emails if email.cohort == cohort}
    if len(rows) != len(source) or len(rows) > 32:
        raise ValueError("Request cohort does not match the frozen benchmark")
    if any(
        not isinstance(row, dict)
        or row.get("message_key") not in source
        or row.get("source_content_hash") != source[row["message_key"]].source_content_hash
        or not isinstance(row.get("numbered_text"), str)
        for row in rows
    ) or len({row["message_key"] for row in rows}) != len(rows):
        raise ValueError("Invalid or duplicated benchmark request")
    prompt_data = json.loads((directory / "prompt.json").read_text(encoding="utf-8"))
    prompt = prompt_data.get("system")
    if (
        prompt_data.get("version") != "source-boundary/v2"
        or not isinstance(prompt, str)
        or not prompt
    ):
        raise ValueError("Groq adapter requires a source-boundary/v2 benchmark")
    input_chars = [len(row["numbered_text"]) for row in rows]
    counts = {
        "cohort": cohort,
        "emails": len(rows),
        "over_input_limit": sum(size > max_input_chars for size in input_chars),
        "max_input_chars": max_input_chars,
        "input_chars_total": sum(input_chars),
        "prompt_sha256": manifest["files_sha256"]["prompt.json"],
        "model": MODEL,
        "adapter_version": ADAPTER_VERSION,
        "reasoning_effort": "low",
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "network_calls": 0,
        "sent": False,
    }
    if not send:
        return counts
    if output is None:
        output = directory / f"groq-{cohort}-predictions.jsonl"
    if not output.resolve().is_relative_to(directory.resolve()):
        raise ValueError("Predictions must remain inside the ignored benchmark directory")
    if output.exists() or output.with_suffix(".metadata.json").exists():
        raise ValueError("Output already exists; choose a new path")
    if api_key is None:
        try:
            configured = GroqCredentials().groq_api_key
        except ValidationError as error:
            raise ValueError("Set GROQ_API_KEY in the repository .env or environment") from error
        if configured is None:
            raise ValueError("Set GROQ_API_KEY in the repository .env or environment")
        api_key = configured.get_secret_value()
    if not api_key.strip():
        raise ValueError("GROQ_API_KEY is empty")
    results: list[Prediction] = []
    failures: dict[str, str] = {}
    usage = Counter[str]()
    per_email_usage: list[dict[str, Any]] = []
    calls = 0
    start = time.monotonic()
    for index, row in enumerate(rows, start=1):
        email = source[row["message_key"]]
        if len(row["numbered_text"]) > max_input_chars:
            results.append(_failed(email, "error"))
            failures[email.message_key] = "input_too_large"
            per_email_usage.append(
                {"ordinal": index, "input_chars": len(row["numbered_text"]), "status": "error"}
            )
            continue
        if calls:
            sleep_fn(interval_seconds)
        print(f"Groq {cohort}: request {index}/{len(rows)}", file=sys.stderr)
        payload = _payload(prompt, row)
        for attempt in range(3):
            calls += 1
            try:
                response = request_fn(payload, api_key)
                prediction, reason = _prediction(response, email)
                results.append(prediction)
                if reason:
                    failures[email.message_key] = reason
                response_usage = response.get("usage")
                measured: dict[str, Any] = {
                    "ordinal": index,
                    "input_chars": len(row["numbered_text"]),
                    "status": prediction.status,
                }
                for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    value = response_usage.get(name) if isinstance(response_usage, dict) else None
                    if isinstance(value, int) and value >= 0:
                        usage[name] += value
                        measured[name] = value
                per_email_usage.append(measured)
                break
            except GroqHTTPFailure as error:
                if error.status in {429, 500, 502, 503, 504} and attempt < 2:
                    sleep_fn(min(60, max(1, error.retry_after or 60)))
                    continue
                results.append(_failed(email, "error"))
                failures[email.message_key] = (
                    f"http_{error.status}_{error.code}" if error.code else f"http_{error.status}"
                )
                per_email_usage.append(
                    {"ordinal": index, "input_chars": len(row["numbered_text"]), "status": "error"}
                )
                break
            except (OSError, ValueError):
                results.append(_failed(email, "error"))
                failures[email.message_key] = "request_or_response_error"
                per_email_usage.append(
                    {"ordinal": index, "input_chars": len(row["numbered_text"]), "status": "error"}
                )
                break
    _load(directory)  # Refuse to publish results for a benchmark changed mid-run.
    metadata = {
        "provider": "groq",
        "model": MODEL,
        "adapter_version": ADAPTER_VERSION,
        "reasoning_effort": "low",
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "cohort": cohort,
        "benchmark_manifest_sha256": sha256_file(directory / "manifest.json"),
        "prompt_sha256": counts["prompt_sha256"],
        "network_calls": calls,
        "elapsed_seconds": round(time.monotonic() - start, 2),
        "usage": dict(usage),
        "per_email_usage": per_email_usage,
        "failures": failures,
        "verified_labels": False,
    }
    _write_private(output, results, metadata)
    return {
        **counts,
        "network_calls": calls,
        "sent": True,
        "status_counts": dict(Counter(row.status for row in results)),
        "predictions_file": str(output),
        "metadata_file": str(output.with_suffix(".metadata.json")),
    }
