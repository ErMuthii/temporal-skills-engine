"""Shared local baseline engine; no training, downloads, or human-label writes."""

import hashlib
import importlib
import os
import time
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from pydantic import BaseModel

from skillgap.annotation.skills import SuggestedSkill
from skillgap.annotation.suggestions import DEFAULT_MODEL, ENTITY_LABELS, Predictor, propose_spans
from skillgap.annotation.taxonomy import TAXONOMY_VERSION, VOCABULARY
from skillgap.core.config import settings
from skillgap.ingestion.manifest import sha256_file

Method = Literal["dictionary", "gliner", "hybrid"]
MODEL_REVISION = "4e091416cf7c3481db542c2a3d26156916f3a47f"
_model: Any = None
_model_lock = Lock()


class ModelUnavailable(RuntimeError):
    pass


class ExtractionResult(BaseModel):
    method: Method
    source_text_hash: str
    taxonomy_version: str = TAXONOMY_VERSION
    taxonomy_sha256: str
    model_id: str | None
    model_revision: str | None
    weights_sha256: str | None
    threshold: float
    latency_ms: float
    counts: dict[str, int]
    mentions: list[SuggestedSkill]


def model_snapshot() -> Path:
    return (
        settings.model_cache_root
        / "hub"
        / "models--urchade--gliner_small-v2.1"
        / "snapshots"
        / MODEL_REVISION
    )


def _load_model() -> Any:
    global _model
    snapshot = model_snapshot()
    if not (snapshot / "pytorch_model.bin").exists():
        raise ModelUnavailable(
            "Pinned local GLiNER checkpoint missing; run make skill-suggest first"
        )
    if _model is None:
        # Also keeps the backbone tokenizer offline; model runs never transmit source text.
        os.environ["HF_HOME"] = str(settings.model_cache_root)
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TOKENIZERS_PARALLELISM"] = "false"
        try:
            module = importlib.import_module("gliner")
            _model = module.GLiNER.from_pretrained(
                str(snapshot), map_location="cpu", local_files_only=True
            )
            _model.eval()
        except (ImportError, OSError, RuntimeError) as error:
            raise ModelUnavailable(
                "Local model unavailable; check the suggestions extra and cache"
            ) from error
    return _model


def extract(
    text: str,
    method: Method,
    threshold: float = 0.4,
    *,
    predictor: Predictor | None = None,
    coordination: bool = True,
) -> ExtractionResult:
    if method not in {"dictionary", "gliner", "hybrid"}:
        raise ValueError("Unknown extraction method")
    if not 0 < threshold < 1 or not text.strip() or len(text) > 50000:
        raise ValueError(
            "Use non-empty text up to 50,000 characters and a threshold between 0 and 1"
        )
    started = time.perf_counter()
    weights: str | None = None
    if method == "dictionary":
        spans, counts = propose_spans(
            text, lambda _: [], threshold=threshold, coordination=coordination
        )
    elif predictor is not None:
        spans, counts = propose_spans(
            text,
            predictor,
            threshold=threshold,
            include_vocabulary=method == "hybrid",
            coordination=coordination,
        )
    else:
        # One CPU inference at a time; HTTP calls run this in a worker thread.
        with _model_lock:
            model = _load_model()
            weights = _weights_hash()

            def predict(chunk: str) -> list[dict[str, Any]]:
                result: list[dict[str, Any]] = model.predict_entities(
                    chunk, ENTITY_LABELS, threshold=threshold
                )
                return result

            spans, counts = propose_spans(
                text,
                predict,
                threshold=threshold,
                include_vocabulary=method == "hybrid",
                coordination=coordination,
            )
    return ExtractionResult(
        method=method,
        source_text_hash=hashlib.sha256(text.encode()).hexdigest(),
        taxonomy_sha256=hashlib.sha256(VOCABULARY.model_dump_json().encode()).hexdigest(),
        model_id=None if method == "dictionary" else DEFAULT_MODEL,
        model_revision=None
        if method == "dictionary"
        else ("injected-test-predictor" if predictor is not None else MODEL_REVISION),
        weights_sha256=weights,
        threshold=threshold,
        latency_ms=round((time.perf_counter() - started) * 1000, 2),
        counts=dict(counts),
        mentions=spans,
    )


_cached_weights_hash: str | None = None


def _weights_hash() -> str:
    global _cached_weights_hash
    if _cached_weights_hash is None:
        _cached_weights_hash = sha256_file(model_snapshot() / "pytorch_model.bin")
    return _cached_weights_hash
