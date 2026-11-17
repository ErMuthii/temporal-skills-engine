"""The fine-tuned skill extractor, loaded once per process and run on uploaded CVs.

Loading takes several seconds, so it starts in a background thread when the API starts and the
health endpoint reports the state. A CV request waits for the model only up to a time limit;
when the model is off, still loading, failed or too slow, the request still succeeds with the
dictionary result and says why the model's suggestions are missing. The CV text never leaves
this process, and nothing about it is logged or stored.
"""

import asyncio
import hashlib
import importlib
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

from skillgap.core.config import settings
from skillgap.extraction.model_spans import windowed

LABEL = "technical skill"
State = Literal["disabled", "loading", "ready", "failed"]
logger = logging.getLogger(__name__)


class CvModel:
    def __init__(self, path: Path | None, threshold: float) -> None:
        self.path = path
        self.threshold = threshold
        self.state: State = "disabled" if path is None else "loading"
        self.version: str | None = None
        self.load_seconds: float | None = None
        self._predict: Any = None
        # The model is not safe to run from two threads at once; one worker serialises calls.
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cv-model")

    def start(self) -> None:
        if self.path is not None and self.state == "loading":
            threading.Thread(target=self._load, name="cv-model-load", daemon=True).start()

    def _load(self) -> None:
        import time

        began = time.perf_counter()
        try:
            assert self.path is not None
            gliner = importlib.import_module("gliner")
            model = gliner.GLiNER.from_pretrained(str(self.path), local_files_only=True)
            model.eval()
            weights = self.path / "pytorch_model.bin"
            digest = (hashlib.sha256(weights.read_bytes()).hexdigest()[:12]
                      if weights.exists() else self.path.name)
            self.version = f"{self.path.name}@{digest}"

            def predict(chunk: str) -> list[dict[str, Any]]:
                found: list[dict[str, Any]] = model.predict_entities(
                    chunk, [LABEL], threshold=self.threshold)
                return found

            self._predict = windowed(predict)
            self.load_seconds = round(time.perf_counter() - began, 1)
            self.state = "ready"
            logger.info("CV model ready in %.1fs (%s)", self.load_seconds, self.version)
        except Exception as error:  # noqa: BLE001 - any load failure leaves the dictionary path
            self.state = "failed"
            logger.warning("CV model failed to load: %s", type(error).__name__)

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "version": self.version, "threshold": self.threshold,
                "load_seconds": self.load_seconds}

    async def spans(self, text: str, timeout: float) -> tuple[list[dict[str, Any]] | None, str]:
        """Model spans for the text, or None with the reason they are missing."""
        if self.state != "ready":
            return None, self.state
        loop = asyncio.get_running_loop()
        try:
            rows = await asyncio.wait_for(
                loop.run_in_executor(self._executor, self._predict, text), timeout)
        except TimeoutError:
            return None, "timeout"
        except Exception:  # noqa: BLE001 - a failed prediction must not fail the upload
            logger.warning("CV model prediction failed")
            return None, "error"
        return [{"start": int(row["start"]), "end": int(row["end"]),
                 "score": round(float(row["score"]), 3)} for row in rows], "ready"


cv_model = CvModel(settings.cv_model_path, settings.cv_model_threshold)
