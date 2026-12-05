"""Index the sample documents in SEED_DIR and pin them.

Idempotent: a file whose normalised content is already indexed is only
(re)pinned, so running this on every start costs nothing after the first run.

    python manage.py seed_demo [--dir PATH]
"""
from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from knowledge.ingestion import ingest_document
from knowledge.models import Document
from rag.errors import RagError
from rag.extract import ALLOWED_EXTENSIONS, extract_text
from rag.sanitize import normalize_document_text, sha256_hex

_H1 = re.compile(r"^#\s+(.+)$", re.M)


class Command(BaseCommand):
    help = "Index and pin the demo sample documents."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=str(settings.SEED_DIR))

    def handle(self, *args, **options):
        seed_dir = Path(options["dir"])
        if not seed_dir.is_dir():
            self.stdout.write(f"seed_demo: {seed_dir} not found, nothing to do")
            return

        files = sorted(p for p in seed_dir.iterdir() if p.suffix.lower() in ALLOWED_EXTENSIONS)
        created = pinned = failed = 0
        for path in files:
            try:
                text = extract_text(path.name, path.read_bytes(), max_pdf_pages=settings.MAX_PDF_PAGES)
                checksum = sha256_hex(normalize_document_text(text))
                existing = Document.objects.filter(checksum=checksum).exclude(status=Document.Status.FAILED).first()
                if existing:
                    if not existing.pinned:
                        existing.pinned = True
                        existing.save(update_fields=["pinned", "updated_at"])
                        pinned += 1
                    continue
                match = _H1.search(text)
                title = (match.group(1).strip() if match else path.stem.replace("-", " ").title())[:255]
                ingest_document(
                    title=title,
                    text=text,
                    source_type=Document.SourceType.UPLOAD,
                    filename=path.name,
                    size_bytes=path.stat().st_size,
                    pinned=True,
                )
                created += 1
            except RagError as exc:
                failed += 1
                self.stderr.write(f"seed_demo: {path.name}: {exc.mode.value}: {exc.detail or exc.public_message}")

        self.stdout.write(f"seed_demo: {created} indexed, {pinned} pinned, {failed} failed, {len(files)} files")
