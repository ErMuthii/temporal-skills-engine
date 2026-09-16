from skillgap.core.security import is_allowed_document


def test_document_extension_is_case_insensitive() -> None:
    assert is_allowed_document("candidate.CV.PDF")


def test_disallowed_document_extension_is_rejected() -> None:
    assert not is_allowed_document("candidate.exe")
