"""Stream Gmail Takeout MBOX files without modifying the source archive.

Python's :class:`mailbox.mbox` opens a mailbox with locking and write-oriented
behaviour. This reader only opens the archive in binary read mode and keeps at
most one message body in memory.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from email.message import Message
from email.parser import BytesHeaderParser
from email.policy import default
from pathlib import Path


@dataclass(frozen=True)
class RawMboxMessage:
    """One RFC message read from an MBOX archive."""

    index: int
    envelope_line: bytes
    content: bytes
    truncated: bool = False


def iter_headers(path: str | Path) -> Iterator[tuple[int, Message]]:
    """Yield parsed headers while skipping message bodies."""

    parser = BytesHeaderParser(policy=default)
    index = 0
    header_lines: list[bytes] = []
    in_headers = False

    with Path(path).open("rb") as stream:
        for line in stream:
            if line.startswith(b"From "):
                if in_headers and header_lines:
                    yield index, parser.parsebytes(b"".join(header_lines))
                index += 1
                header_lines = []
                in_headers = True
                continue

            if in_headers:
                if line in (b"\n", b"\r\n"):
                    yield index, parser.parsebytes(b"".join(header_lines))
                    header_lines = []
                    in_headers = False
                else:
                    header_lines.append(line)

        if in_headers and header_lines:
            yield index, parser.parsebytes(b"".join(header_lines))


def iter_messages(
    path: str | Path,
    *,
    limit: int | None = None,
    max_message_bytes: int = 20 * 1024 * 1024,
) -> Iterator[RawMboxMessage]:
    """Yield complete messages with bounded per-message memory.

    A message larger than ``max_message_bytes`` is yielded in truncated form.
    Downstream code can retain its provenance and flag it for review rather
    than exhausting memory or silently omitting it.
    """

    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")
    if max_message_bytes < 1:
        raise ValueError("max_message_bytes must be at least 1")

    index = 0
    envelope = b""
    payload = bytearray()
    truncated = False

    def current() -> RawMboxMessage:
        return RawMboxMessage(index, envelope, bytes(payload), truncated)

    with Path(path).open("rb") as stream:
        for line in stream:
            if line.startswith(b"From "):
                if index:
                    yield current()
                    if limit is not None and index >= limit:
                        return
                index += 1
                envelope = line.rstrip(b"\r\n")
                payload = bytearray()
                truncated = False
                continue

            if not index or truncated:
                continue

            if len(payload) + len(line) <= max_message_bytes:
                payload.extend(line)
            else:
                truncated = True

        if index and (limit is None or index <= limit):
            yield current()
