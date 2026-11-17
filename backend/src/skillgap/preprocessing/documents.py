"""Text from uploaded documents, identified by their content rather than their file name."""

import importlib
import io
import zipfile

# A .docx is a zip; refuse archives that would inflate far beyond any real document.
MAX_DOCX_UNCOMPRESSED_BYTES = 50_000_000


class UnreadableDocument(ValueError):
    pass


def document_kind(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" in archive.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
        raise UnreadableDocument("Only Word .docx files are supported among zipped formats")
    if b"\x00" in data:
        raise UnreadableDocument("Upload a PDF, Word .docx, or plain-text file")
    return "text"


def document_text(data: bytes, *, max_pages: int | None = None) -> str:
    """Selectable text from a PDF, Word .docx (paragraphs and tables) or UTF-8 text file."""
    kind = document_kind(data)
    if kind == "text":
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise UnreadableDocument("Plain-text files must be UTF-8") from error
    if kind == "docx":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(info.file_size for info in archive.infolist()) > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise UnreadableDocument("This Word file expands to an unreasonable size")
        document = importlib.import_module("docx").Document(io.BytesIO(data))
        parts = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:
            parts += [cell.text for row in table.rows for cell in row.cells]
        return "\n".join(parts)
    pypdf = importlib.import_module("pypdf")
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        pages = reader.pages
        if max_pages is not None and len(pages) > max_pages:
            raise UnreadableDocument(f"PDFs are limited to {max_pages} pages")
        text = "\n".join((page.extract_text() or "") for page in pages)
    except pypdf.errors.PdfReadError as error:
        raise UnreadableDocument("This PDF could not be read") from error
    if len(text.strip()) < 50:
        raise UnreadableDocument(
            "This PDF has no selectable text (a scanned PDF?). Export it as text or Word, "
            "or run it through OCR first."
        )
    return text
