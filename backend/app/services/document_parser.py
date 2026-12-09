"""Multi-format and multi-style legal document parser."""

from dataclasses import dataclass, field
import json
import re
from typing import Any, Dict, List, Optional

import pymupdf


SUPPORTED_FORMATS = ("pdf", "json", "markdown", "transcript", "text")

CASE_NUMBER_RE = re.compile(
    r"\b(?:Case\s*(?:No\.?|#)?|Docket\s*(?:No\.?|#)?)\s*[:#]?\s*([A-Z0-9-]+(?:/[A-Z0-9-]+)?)",
    re.IGNORECASE,
)
DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},\s+\d{4})\b"
)
PARTY_VS_RE = re.compile(
    r"([A-Z][A-Za-z0-9.,&\s]{2,40}?)\s+v\.\s+([A-Z][A-Za-z0-9.,&\s]{2,40}?)(?:,|\n|$)"
)
HEADING_RE = re.compile(r"^(?:#{1,4}\s+.+|[A-Z][A-Z0-9\s,&-]{3,60}:?)$", re.MULTILINE)
TRANSCRIPT_SPEAKER_RE = re.compile(r"^(Q\.|A\.|THE COURT:|COUNSEL:|WITNESS:)", re.MULTILINE)


@dataclass
class ParsedDocument:
    """Normalized representation of a parsed legal document across input formats."""

    filename: str
    source_format: str
    detected_style: str
    raw_text: str
    pages: List[str] = field(default_factory=list)
    sections: List[Dict[str, str]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "filename": self.filename,
            "source_format": self.source_format,
            "detected_style": self.detected_style,
            "page_count": len(self.pages) if self.pages else 1,
            "char_count": len(self.raw_text),
            "sections": self.sections,
            "metadata": self.metadata,
        }


class DocumentParser:
    """Parse PDF, JSON, Markdown, deposition transcripts, and plain-text legal filings."""

    @classmethod
    def parse_bytes(
        cls,
        content: bytes,
        filename: str = "document.txt",
        max_pages: int = 10,
    ) -> ParsedDocument:
        """Parse raw file bytes into a normalized `ParsedDocument`."""
        lower_name = filename.lower()
        if lower_name.endswith(".pdf"):
            return cls._parse_pdf(content, filename, max_pages=max_pages)

        decoded = content.decode("utf-8", errors="replace")
        return cls.parse_text(decoded, filename=filename)

    @classmethod
    def parse_text(cls, text: str, filename: str = "document.txt") -> ParsedDocument:
        """Parse text/JSON/Markdown/transcript content into a normalized `ParsedDocument`."""
        lower_name = filename.lower()
        stripped = (text or "").strip()

        if lower_name.endswith(".json") or (stripped.startswith("{") and stripped.endswith("}")):
            try:
                payload = json.loads(stripped)
                if isinstance(payload, dict):
                    return cls._parse_json_dict(payload, filename)
            except json.JSONDecodeError:
                pass

        source_format = "markdown" if lower_name.endswith(".md") or "## " in stripped or "# " in stripped else "text"
        if TRANSCRIPT_SPEAKER_RE.search(stripped):
            source_format = "transcript"

        sections = cls._extract_sections(stripped)
        metadata = cls._extract_metadata(stripped, sections)
        detected_style = cls._infer_style(stripped, source_format)

        return ParsedDocument(
            filename=filename,
            source_format=source_format,
            detected_style=detected_style,
            raw_text=stripped,
            pages=[stripped] if stripped else [],
            sections=sections,
            metadata=metadata,
        )

    @classmethod
    def _parse_pdf(cls, content: bytes, filename: str, max_pages: int = 10) -> ParsedDocument:
        doc = pymupdf.open(stream=content, filetype="pdf")
        try:
            page_limit = min(doc.page_count, max_pages)
            pages: List[str] = []
            for idx in range(page_limit):
                pages.append(doc[idx].get_text().strip())
        finally:
            doc.close()

        combined = "\n\n".join(
            f"--- PAGE {i + 1} ---\n{page_text}" for i, page_text in enumerate(pages) if page_text
        )
        sections = cls._extract_sections(combined)
        metadata = cls._extract_metadata(combined, sections)
        metadata["pdf_pages_extracted"] = len(pages)
        detected_style = cls._infer_style(combined, "pdf")

        return ParsedDocument(
            filename=filename,
            source_format="pdf",
            detected_style=detected_style,
            raw_text=combined,
            pages=pages,
            sections=sections,
            metadata=metadata,
        )

    @classmethod
    def _parse_json_dict(cls, payload: Dict[str, Any], filename: str) -> ParsedDocument:
        sections: List[Dict[str, str]] = []
        text_parts: List[str] = []
        for key, value in payload.items():
            rendered = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
            sections.append({"heading": str(key), "content": rendered})
            text_parts.append(f"{key}: {rendered}")

        combined = "\n".join(text_parts)
        metadata = cls._extract_metadata(combined, sections)
        for meta_key in ("title", "case_number", "court", "date", "doc_type"):
            if meta_key in payload and payload[meta_key]:
                metadata[meta_key] = payload[meta_key]

        detected_style = str(payload.get("doc_type") or cls._infer_style(combined, "json"))
        return ParsedDocument(
            filename=filename,
            source_format="json",
            detected_style=detected_style,
            raw_text=combined,
            pages=[combined] if combined else [],
            sections=sections,
            metadata=metadata,
        )

    @staticmethod
    def _extract_sections(text: str) -> List[Dict[str, str]]:
        if not text:
            return []
        lines = text.splitlines()
        sections: List[Dict[str, str]] = []
        current_heading = "Body"
        current_lines: List[str] = []

        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if HEADING_RE.match(stripped) and len(stripped) <= 80:
                if current_lines or current_heading != "Body":
                    sections.append(
                        {"heading": current_heading, "content": "\n".join(current_lines).strip()}
                    )
                    current_lines = []
                current_heading = stripped.lstrip("# ").rstrip(":")
            else:
                current_lines.append(stripped)

        if current_lines:
            sections.append({"heading": current_heading, "content": "\n".join(current_lines).strip()})
        return sections

    @staticmethod
    def _extract_metadata(text: str, sections: List[Dict[str, str]]) -> Dict[str, Any]:
        case_match = CASE_NUMBER_RE.search(text)
        party_match = PARTY_VS_RE.search(text)
        dates = DATE_RE.findall(text)

        parties: List[str] = []
        if party_match:
            parties = [party_match.group(1).strip(), party_match.group(2).strip()]

        title = sections[0]["heading"] if sections else "Untitled Document"
        return {
            "title": title,
            "case_number": case_match.group(1) if case_match else None,
            "parties": parties,
            "dates": dates[:5],
            "section_count": len(sections),
        }

    @staticmethod
    def _infer_style(text: str, source_format: str) -> str:
        lower = text.lower()
        if source_format == "transcript" or ("q." in lower and "a." in lower) or "deposition" in lower:
            return "deposition_transcript"
        if any(k in lower for k in ("motion to", "memorandum of law", "plaintiff moves", "prayer for relief")):
            return "court_motion"
        if any(k in lower for k in ("non-disclosure", "confidentiality agreement", "hereinafter", "indemnify")):
            return "contract_nda"
        if any(k in lower for k in ("opinion of the court", "it is ordered", "affirmed", "reversed and remanded")):
            return "judicial_opinion"
        if any(k in lower for k in ("notice of", "subpoena", "exhibit", "chain of custody")):
            return "evidentiary_notice"
        return "general_legal"
