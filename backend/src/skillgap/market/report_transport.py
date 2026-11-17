"""Lossless compact transport for large, immutable completed trend reports.

The statistics contract stays unchanged for internal callers and existing clients.
Only the opt-in HTTP representation uses column arrays; the UI restores the objects.
Cache compressed bytes rather than hundreds of thousands of Python period objects.
"""

import base64
import gzip
import json
from collections import OrderedDict
from hashlib import sha256
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from skillgap.database.models import MarketTrendCache

FORMAT = "trend-columns/v1"
PERIOD_COLUMNS = (
    "postings_mentioning_skill", "mention_occurrences", "share_pct",
    "change_percentage_points", "relative_change_pct", "comparison_state",
)
MAX_CACHE_BYTES = 24 * 1024 * 1024
MAX_CACHE_ENTRIES = 16


def compact_report(report: dict[str, Any]) -> dict[str, Any]:
    return {
        **report,
        "format": FORMAT,
        "skills": [
            {
                **skill,
                "periods": [[row[column] for column in PERIOD_COLUMNS]
                            for row in skill["periods"]],
            }
            for skill in report["skills"]
        ],
    }


def encode_report(report: dict[str, Any]) -> bytes:
    document = json.dumps(compact_report(report), ensure_ascii=False, separators=(",", ":"))
    return gzip.compress(document.encode(), compresslevel=3, mtime=0)


class ReportBytesCache:
    """An LRU bounded by bytes and entry count; never stores partial reports."""

    def __init__(self, max_bytes: int = MAX_CACHE_BYTES, max_entries: int = MAX_CACHE_ENTRIES):
        self.max_bytes = max_bytes
        self.max_entries = max_entries
        self.entries: OrderedDict[str, bytes] = OrderedDict()
        self.size = 0

    def get(self, key: str) -> bytes | None:
        value = self.entries.get(key)
        if value is not None:
            self.entries.move_to_end(key)
        return value

    def put(self, key: str, body: bytes) -> None:
        if key in self.entries:
            self.size -= len(self.entries.pop(key))
        if len(body) > self.max_bytes:
            return
        self.entries[key] = body
        self.size += len(body)
        while self.size > self.max_bytes or len(self.entries) > self.max_entries:
            _, oldest = self.entries.popitem(last=False)
            self.size -= len(oldest)


completed_reports = ReportBytesCache()


def wire_cache_key(statistics_key: str) -> str:
    return sha256(f"{FORMAT}:{statistics_key}".encode()).hexdigest()


async def saved_report(session: AsyncSession, key: str) -> bytes | None:
    cached = await session.get(MarketTrendCache, key)
    if cached is None:
        return None
    return base64.b64decode(cached.report["gzip_base64"])


async def save_report(session: AsyncSession, key: str, batch_id: str, body: bytes) -> None:
    await session.execute(insert(MarketTrendCache).values(
        cache_key=key, batch_id=batch_id,
        report={"format": FORMAT, "gzip_base64": base64.b64encode(body).decode("ascii")},
    ).on_conflict_do_nothing(index_elements=[MarketTrendCache.cache_key]))
    await session.commit()


def accepts_gzip(header: str) -> bool:
    for item in header.lower().split(","):
        name, *parameters = item.strip().split(";")
        if name.strip() != "gzip":
            continue
        try:
            quality = next((float(p.strip()[2:]) for p in parameters
                            if p.strip().startswith("q=")), 1.0)
        except ValueError:
            continue
        if quality > 0:
            return True
    return False


def report_response(body: bytes, accept_encoding: str, *, completed: bool) -> Response:

    use_gzip = accepts_gzip(accept_encoding)
    headers = {"Vary": "Accept-Encoding", "Cache-Control": (
        "private, max-age=3600" if completed else "no-store"
    )}
    if use_gzip:
        headers["Content-Encoding"] = "gzip"
    return Response(body if use_gzip else gzip.decompress(body),
                    media_type="application/json", headers=headers)
