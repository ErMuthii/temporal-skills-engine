"""Privacy-reducing transformations for imported job alerts."""

from __future__ import annotations

import re

EMAIL_PATTERN = re.compile(
    r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w-]|\.[\w-])",
    re.IGNORECASE,
)

# The source archive is Kenyan, so this deliberately targets common Kenyan
# local and international formats without treating arbitrary long numbers as
# telephone numbers.
KENYAN_PHONE_PATTERN = re.compile(
    r"(?<!\w)(?:\+?254[\s().-]*(?:0[\s().-]*)?|0)(?:\d[\s().-]*){8,9}(?!\w)",
)


def redact_personal_contacts(text: str) -> str:
    """Remove contact details that are unnecessary for labour-market analysis."""

    text = EMAIL_PATTERN.sub("[email redacted]", text)
    return KENYAN_PHONE_PATTERN.sub("[phone redacted]", text)
