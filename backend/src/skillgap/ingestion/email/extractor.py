"""Convert an RFC email message into a privacy-reduced staging record."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import UTC
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from skillgap.ingestion.email.mbox_reader import RawMboxMessage
from skillgap.ingestion.email.privacy import redact_personal_contacts

TRACKING_PARAMETERS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "source",
    "trk",
}


class _VisibleHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text_parts: list[str] = []
        self.links: list[str] = []
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "head"}:
            self._ignored_depth += 1
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)
        if tag in {"br", "p", "div", "li", "tr", "h1", "h2", "h3"}:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "head"} and self._ignored_depth:
            self._ignored_depth -= 1
        if tag in {"p", "div", "li", "tr"}:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignored_depth:
            self.text_parts.append(data)

    def result(self) -> tuple[str, list[str]]:
        return "".join(self.text_parts), self.links


@dataclass(frozen=True)
class StagedEmailAlert:
    """Privacy-reduced message evidence before vacancy-level splitting."""

    schema_version: str
    message_key: str
    sent_at: str | None
    subject: str
    sender_domain: str | None
    text: str
    links: list[str]
    content_hash: str
    source_message_index: int
    truncated: bool
    warnings: list[str]

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _normalise_text(text: str, max_characters: int) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = redact_personal_contacts(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:max_characters]


def _clean_url(url: str) -> str | None:
    if not url.lower().startswith(("http://", "https://")):
        return None
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.password:
        return None
    if redact_personal_contacts(parts.path) != parts.path:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    hostname = parts.hostname.lower()
    netloc = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        netloc = f"{netloc}:{port}"
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMETERS
        if redact_personal_contacts(key) == key and redact_personal_contacts(value) == value
    ]
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, urlencode(query), ""))


def _body_parts(message: EmailMessage) -> tuple[list[str], list[str]]:
    plain_parts: list[str] = []
    html_parts: list[str] = []

    parts = message.walk() if message.is_multipart() else (message,)
    for part in parts:
        if part.get_content_disposition() == "attachment":
            continue
        content_type = part.get_content_type()
        if content_type not in {"text/plain", "text/html"}:
            continue
        try:
            content = part.get_content()
        except (LookupError, UnicodeDecodeError):
            payload = part.get_payload(decode=True)
            content = (
                payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else ""
            )
        if not isinstance(content, str):
            continue
        if content_type == "text/plain":
            plain_parts.append(content)
        else:
            html_parts.append(content)

    return plain_parts, html_parts


def _html_content(html_parts: list[str]) -> tuple[list[str], list[str]]:
    body_fragments: list[str] = []
    links: list[str] = []
    for html in html_parts:
        parser = _VisibleHTMLParser()
        parser.feed(html)
        text, discovered_links = parser.result()
        body_fragments.append(text)
        links.extend(discovered_links)
    return body_fragments, links


def extract_staged_alert(
    raw: RawMboxMessage,
    *,
    max_characters: int = 200_000,
) -> StagedEmailAlert:
    """Extract one message without retaining recipient headers or sender addresses."""

    if max_characters < 1:
        raise ValueError("max_characters must be at least 1")

    message = BytesParser(policy=policy.default).parsebytes(raw.content)
    warnings: list[str] = []
    if raw.truncated:
        warnings.append("message_exceeded_size_limit")

    plain_parts, html_parts = _body_parts(message)
    html_text, links = _html_content(html_parts)
    body = "\n\n".join(plain_parts if plain_parts else html_text)

    if not body.strip():
        warnings.append("no_readable_body")

    clean_text = _normalise_text(body, max_characters)
    if len(body) > max_characters:
        warnings.append("body_text_truncated")

    clean_links = sorted({clean for url in links if (clean := _clean_url(url))})
    sender_address = parseaddr(str(message.get("From", "")))[1].lower()
    sender_domain = sender_address.rsplit("@", 1)[-1] if "@" in sender_address else None

    sent_at: str | None = None
    date_header = message.get("Date")
    if date_header:
        try:
            parsed = parsedate_to_datetime(str(date_header))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            sent_at = parsed.astimezone(UTC).isoformat()
        except (TypeError, ValueError, OverflowError):
            warnings.append("invalid_date_header")
    else:
        warnings.append("missing_date_header")

    subject = _normalise_text(str(message.get("Subject", "")), 500)
    message_id = str(message.get("Message-ID", "")).strip()
    content_hash = sha256(clean_text.encode("utf-8")).hexdigest()
    message_key_source = message_id or f"{sent_at}|{subject}|{content_hash}"
    message_key = sha256(message_key_source.encode("utf-8")).hexdigest()

    return StagedEmailAlert(
        schema_version="email-alert/v1",
        message_key=message_key,
        sent_at=sent_at,
        subject=subject,
        sender_domain=sender_domain,
        text=clean_text,
        links=clean_links,
        content_hash=content_hash,
        source_message_index=raw.index,
        truncated=raw.truncated,
        warnings=warnings,
    )
