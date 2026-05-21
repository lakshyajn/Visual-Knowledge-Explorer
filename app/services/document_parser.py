"""
document_parser.py
──────────────────
Converts uploaded files (PDF, DOCX, TXT, MD) into a flat list of
overlapping text chunks ready for NLP and embedding.

Design decisions:
- We keep chunks at ~800 chars so they fit comfortably inside a
  single spaCy doc and a single LLM context window.
- Overlap ensures that entities mentioned near chunk boundaries
  aren't lost.
"""

import re
import uuid
from pathlib import Path
from dataclasses import dataclass, field

import fitz          # PyMuPDF
import docx          # python-docx

try:
    from pptx import Presentation
except ImportError:
    Presentation = None

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:
    genai = None


@dataclass
class TextChunk:
    chunk_id: str
    document_id: str
    text: str
    page: int | None = None   # only meaningful for PDFs
    metadata: dict = field(default_factory=dict)


class DocumentParser:
    def __init__(self, chunk_size: int = 800, chunk_overlap: int = 100):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    # ── Public interface ──────────────────────────────────────────────────────

    def parse(self, file_path: str | Path, document_id: str) -> list[TextChunk]:
        """
        Entry point. Dispatches to the correct parser based on extension,
        then splits the extracted text into overlapping chunks.
        """
        path = Path(file_path)
        suffix = path.suffix.lower()

        if suffix == ".pdf":
            pages = self._parse_pdf(path)
        elif suffix == ".docx":
            pages = self._parse_docx(path)
        elif suffix in (".txt", ".md"):
            pages = self._parse_text(path)
        elif suffix == ".pptx":
            pages = self._parse_pptx(path)
        elif suffix in (".png", ".jpg", ".jpeg"):
            pages = self._parse_image(path)
        else:
            raise ValueError(f"Unsupported file type: {suffix}")

        chunks: list[TextChunk] = []
        for page_num, text in pages:
            for chunk_text in self._split_text(text):
                chunks.append(
                    TextChunk(
                        chunk_id=str(uuid.uuid4()),
                        document_id=document_id,
                        text=chunk_text,
                        page=page_num,
                    )
                )
        return chunks

    # ── File-type parsers ─────────────────────────────────────────────────────

    def _parse_pdf(self, path: Path) -> list[tuple[int, str]]:
        """Returns list of (page_number, text) tuples."""
        pages = []
        with fitz.open(str(path)) as doc:
            for i, page in enumerate(doc, start=1):
                text = page.get_text("text")
                cleaned = self._clean_text(text)
                if cleaned:
                    pages.append((i, cleaned))
        return pages

    def _parse_docx(self, path: Path) -> list[tuple[int, str]]:
        """DOCX has no concept of pages at this level; we treat it as page 1."""
        document = docx.Document(str(path))
        full_text = "\n".join(
            para.text for para in document.paragraphs if para.text.strip()
        )
        cleaned = self._clean_text(full_text)
        return [(1, cleaned)] if cleaned else []

    def _parse_text(self, path: Path) -> list[tuple[int, str]]:
        text = path.read_text(encoding="utf-8", errors="ignore")
        cleaned = self._clean_text(text)
        return [(1, cleaned)] if cleaned else []

    def _parse_pptx(self, path: Path) -> list[tuple[int, str]]:
        """Extract text from PowerPoint slides."""
        if Presentation is None:
            raise ImportError("python-pptx is required for PPTX files. pip install python-pptx")
        prs = Presentation(str(path))
        pages = []
        for i, slide in enumerate(prs.slides, start=1):
            texts = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    texts.append(shape.text.strip())
            if texts:
                cleaned = self._clean_text("\n".join(texts))
                if cleaned:
                    pages.append((i, cleaned))
        return pages

    def _parse_image(self, path: Path) -> list[tuple[int, str]]:
        """Use Gemini Vision to extract text/description from images."""
        if genai is None:
            raise ImportError("google-genai is required for image parsing.")
        from app.config import get_settings
        settings = get_settings()
        client = genai.Client(api_key=settings.gemini_api_key)
        
        image_bytes = path.read_bytes()
        mime_map = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
        mime_type = mime_map.get(path.suffix.lower(), "image/png")
        
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[
                genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                "Extract ALL text visible in this image. If it's a diagram or chart, describe the content, labels, and relationships in detail. Return the extracted text and descriptions."
            ]
        )
        text = response.text.strip() if response.text else ""
        cleaned = self._clean_text(text)
        return [(1, cleaned)] if cleaned else []

    # ── Chunking ──────────────────────────────────────────────────────────────

    def _split_text(self, text: str) -> list[str]:
        """
        Sliding-window chunker. Tries to split on sentence boundaries
        so chunks don't cut mid-sentence.
        """
        # Normalise whitespace
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return []

        chunks: list[str] = []
        start = 0

        while start < len(text):
            end = start + self.chunk_size

            if end >= len(text):
                chunks.append(text[start:])
                break

            # Try to end on a sentence boundary (. ! ?) within last 200 chars
            boundary = self._find_sentence_boundary(text, end)
            chunks.append(text[start:boundary])
            start = boundary - self.chunk_overlap   # step back for overlap

        return [c.strip() for c in chunks if c.strip()]

    def _find_sentence_boundary(self, text: str, end: int) -> int:
        """
        Search backwards from `end` for the last sentence-ending punctuation.
        Falls back to `end` if nothing found in the search window.
        """
        search_start = max(0, end - 200)
        segment = text[search_start:end]

        # Find last occurrence of . ! ?
        for i in range(len(segment) - 1, -1, -1):
            if segment[i] in ".!?":
                return search_start + i + 1

        return end   # fallback: hard cut

    # ── Utilities ─────────────────────────────────────────────────────────────

    @staticmethod
    def _clean_text(text: str) -> str:
        """
        Remove control characters and normalise whitespace while keeping
        paragraph breaks (single newline becomes a space; double keeps intent).
        """
        # Replace smart quotes with ASCII equivalents
        text = text.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
        # Remove non-printable characters except newlines
        text = re.sub(r"[^\S\n]+", " ", text)          # collapse inline spaces
        text = re.sub(r"\n{3,}", "\n\n", text)          # max 2 consecutive newlines
        text = re.sub(r"[^\x09\x0A\x20-\x7E\u00A0-\uFFFF]", "", text)
        return text.strip()