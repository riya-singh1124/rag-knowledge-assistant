"""Text extraction from uploaded files."""
from __future__ import annotations

import io

from .errors import FailureMode, RagError

ALLOWED_EXTENSIONS = {".txt", ".md", ".markdown", ".pdf"}

# Accepted MIME types per extension (browsers vary, so be a little lenient).
ALLOWED_CONTENT_TYPES = {
    ".txt": {"text/plain", "application/octet-stream", ""},
    ".md": {"text/markdown", "text/x-markdown", "text/plain", "application/octet-stream", ""},
    ".markdown": {"text/markdown", "text/x-markdown", "text/plain", "application/octet-stream", ""},
    ".pdf": {"application/pdf", "application/x-pdf", "application/octet-stream"},
}

PDF_MAGIC = b"%PDF-"


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    # Latin-1 never fails; acceptable for legacy plain-text files.
    return data.decode("latin-1")


def _extract_pdf(data: bytes, max_pages: int) -> str:
    if not data.startswith(PDF_MAGIC):
        raise RagError(FailureMode.UNSUPPORTED_FILE, "File is not a valid PDF.")
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise RagError(
            FailureMode.EXTRACTION_FAILED, "PDF support is not installed on the server."
        ) from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise RagError(FailureMode.EXTRACTION_FAILED, "Encrypted PDFs are not supported.")
        if len(reader.pages) > max_pages:
            raise RagError(
                FailureMode.VALIDATION_ERROR,
                f"PDF has {len(reader.pages)} pages; the limit is {max_pages}.",
            )
        pages = [(page.extract_text() or "") for page in reader.pages]
    except RagError:
        raise
    except Exception as exc:
        raise RagError(
            FailureMode.EXTRACTION_FAILED,
            "Could not read text from this PDF.",
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    return "\n\n".join(pages)


def extract_text(filename: str, data: bytes, *, max_pdf_pages: int = 500) -> str:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise RagError(
            FailureMode.UNSUPPORTED_FILE,
            f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
        )
    if ext == ".pdf":
        return _extract_pdf(data, max_pdf_pages)
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise RagError(FailureMode.UNSUPPORTED_FILE, "File looks binary, not text.")
    return _decode_text(data)
