from pathlib import PurePath

ALLOWED_DOCUMENT_EXTENSIONS = {".pdf", ".doc", ".docx", ".txt"}


def is_allowed_document(filename: str) -> bool:
    """Return whether a user-supplied document has an allowed extension."""

    return PurePath(filename).suffix.lower() in ALLOWED_DOCUMENT_EXTENSIONS
