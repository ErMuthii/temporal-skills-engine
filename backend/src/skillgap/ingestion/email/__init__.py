"""Email archive ingestion."""

from skillgap.ingestion.email.extractor import StagedEmailAlert, extract_staged_alert
from skillgap.ingestion.email.mbox_reader import RawMboxMessage, iter_headers, iter_messages

__all__ = [
    "RawMboxMessage",
    "StagedEmailAlert",
    "extract_staged_alert",
    "iter_headers",
    "iter_messages",
]
