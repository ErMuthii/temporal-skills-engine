"""Download only the declared public audit inputs, pinned to immutable versions."""

import json
from pathlib import Path

import httpx

from skillgap.market.corpus import OPENJOB_REPO, OPENJOB_REVISION


def download(url: str, destination: Path, max_bytes: int) -> None:
    if destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".partial")
    try:
        with (
            httpx.Client(follow_redirects=True, timeout=120) as client,
            client.stream("GET", url) as response,
        ):
            response.raise_for_status()
            if int(response.headers.get("content-length", 0)) > max_bytes:
                raise ValueError("Public file exceeds the configured download bound")
            received = 0
            with temporary.open("wb") as handle:
                for chunk in response.iter_bytes():
                    received += len(chunk)
                    if received > max_bytes:
                        raise ValueError("Public file exceeds the configured download bound")
                    handle.write(chunk)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def fetch_audit_inputs(data_root: Path) -> dict[str, str]:
    root = data_root / "raw/global"
    urls = {
        "kaggle-v1/dataset.zip": "https://www.kaggle.com/api/v1/datasets/download/q1n9huan/global-job-market-postings-dataset?datasetVersionNumber=1",
        "openjobdata/metadata.json": f"https://huggingface.co/api/datasets/{OPENJOB_REPO}/revision/{OPENJOB_REVISION}",
        "openjobdata/legacy-2026-07-01.parquet": f"https://huggingface.co/datasets/{OPENJOB_REPO}/resolve/{OPENJOB_REVISION}/data/changes/minimal/date=2026-07-01/2026-07-01.parquet",
        "openjobdata/legacy-full-2026-07-01.parquet": f"https://huggingface.co/datasets/{OPENJOB_REPO}/resolve/{OPENJOB_REVISION}/data/changes/full/date=2026-07-01/2026-07-01.parquet",
    }
    for name, url in urls.items():
        download(url, root / name, 150_000_000)
    metadata = json.loads((root / "openjobdata/metadata.json").read_text())
    if metadata["sha"] != OPENJOB_REVISION:
        raise ValueError("OpenJobData metadata is not the requested pinned revision")
    return urls
