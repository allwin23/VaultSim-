"""Unit tests for multi-format legal document parsing and classification."""

import json
import pymupdf

from app.services.document_parser import DocumentParser
from app.services.text_classifier import LegalTextClassifier


def test_parse_markdown_court_motion_and_classify():
    text = (
        "# MOTION TO DISMISS\n"
        "Case No. 24-CV-1098\n"
        "Plaintiff Alice Vance v. Apex Logistics Inc.\n"
        "MEMORANDUM OF LAW:\n"
        "Plaintiff respectfully submits this Motion to Dismiss and Prayer for Relief.\n"
    )
    parsed = DocumentParser.parse_text(text, filename="motion.md")
    assert parsed.source_format == "markdown"
    assert parsed.detected_style == "court_motion"
    assert parsed.metadata["case_number"] == "24-CV-1098"
    assert len(parsed.sections) >= 2

    cls_res = LegalTextClassifier.classify(parsed.raw_text, hinted_style=parsed.detected_style)
    assert cls_res.label == "court_motion"
    assert cls_res.confidence > 0.25


def test_parse_json_contract_and_classify():
    payload = {
        "title": "Mutual Non-Disclosure Agreement",
        "effective_date": "2026-01-15",
        "body": "This Confidentiality Agreement hereinafter governs Confidential Information and governing law.",
    }
    parsed = DocumentParser.parse_text(json.dumps(payload), filename="nda.json")
    assert parsed.source_format == "json"
    assert parsed.detected_style == "contract_nda"

    cls_res = LegalTextClassifier.classify(parsed.raw_text, hinted_style=parsed.detected_style)
    assert cls_res.label == "contract_nda"


def test_parse_deposition_transcript_and_classify():
    text = (
        "DEPOSITION TRANSCRIPT\n"
        "Witness: Marcus Reed\n"
        "Q. Did you review the sworn testimony from direct examination?\n"
        "A. Yes, counsel.\n"
    )
    parsed = DocumentParser.parse_text(text, filename="depo.txt")
    assert parsed.source_format == "transcript"
    assert parsed.detected_style == "deposition_transcript"

    cls_res = LegalTextClassifier.classify(parsed.raw_text, hinted_style=parsed.detected_style)
    assert cls_res.label == "deposition_transcript"


def test_parse_pdf_judicial_opinion():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "OPINION OF THE COURT\nCase No. 25-APP-402\n"
        "Upon review of precedent in this circuit, the judgment is AFFIRMED. It is ordered.",
    )
    pdf_bytes = doc.write()
    doc.close()

    parsed = DocumentParser.parse_bytes(pdf_bytes, filename="opinion.pdf")
    assert parsed.source_format == "pdf"
    assert parsed.detected_style == "judicial_opinion"
    assert parsed.metadata["pdf_pages_extracted"] == 1

    cls_res = LegalTextClassifier.classify(parsed.raw_text, hinted_style=parsed.detected_style)
    assert cls_res.label == "judicial_opinion"
