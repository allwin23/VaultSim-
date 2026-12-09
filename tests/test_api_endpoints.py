"""FastAPI endpoint integration tests using TestClient (no external DB/Redis/LLM required)."""

from fastapi.testclient import TestClient
import pymupdf

from app.core.database import get_db
from app.main import app


class _DummyDB:
    def close(self):
        pass


def _override_get_db():
    yield _DummyDB()


app.dependency_overrides[get_db] = _override_get_db
client = TestClient(app)


def test_health_and_metrics_endpoints():
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "healthy"
    assert "version" in body

    metrics = client.get("/api/metrics")
    assert metrics.status_code == 200
    m_body = metrics.json()
    assert "pipeline" in m_body
    assert "metrics" in m_body


def test_sanitize_text_endpoint():
    resp = client.post(
        "/api/sanitize/text",
        headers={"X-Session-ID": "test-sess-1", "X-Processing-ID": "proc-1"},
        json={
            "text": "Witness: Clara Oswald, email clara@example.org, phone 415-555-0101, Subpoena Exhibit B.",
            "filename": "notice.txt",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "clara@example.org" not in data["sanitized_text"]
    assert "415-555-0101" not in data["sanitized_text"]
    assert data["classification"]["label"] == "evidentiary_notice"
    assert data["leak_scan"]["protected"] is True


def test_sanitize_pdf_endpoint_with_generated_pdf():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "CONFIDENTIALITY AGREEMENT\nSignatory: David Chen\nEmail: david.chen@example.com\nGoverning Law applies.",
    )
    pdf_bytes = doc.write()
    doc.close()

    resp = client.post(
        "/api/sanitize/pdf",
        headers={"X-Session-ID": "test-sess-pdf", "X-Processing-ID": "proc-pdf-1"},
        files={"file": ("nda.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert "X-Classification" in resp.headers
    assert "X-Leak-Scan" in resp.headers


def test_chat_and_courtroom_analyze_endpoints():
    chat_resp = client.post(
        "/api/chat",
        headers={"X-Session-ID": "test-sess-chat"},
        json={
            "message": "Evaluate motion filed by Plaintiff Nora Reed (nora@example.org).",
            "documents": [
                {
                    "filename": "motion.txt",
                    "text": "MOTION TO DISMISS\nPlaintiff Nora Reed moves for summary judgment.",
                }
            ],
        },
    )
    assert chat_resp.status_code == 200
    chat_data = chat_resp.json()
    assert len(chat_data["agent_trace"]) == 4
    assert chat_data["protection"]["protected"] is True
    assert "nora@example.org" not in chat_data["verdict"]

    court_resp = client.post(
        "/api/courtroom/analyze",
        headers={"X-Session-ID": "test-sess-court"},
        json={
            "question": "Summarize liabilities and defenses.",
            "documents": [
                {
                    "filename": "opinion.txt",
                    "text": "OPINION OF THE COURT\nIt is ordered that judgment is affirmed.",
                }
            ],
        },
    )
    assert court_resp.status_code == 200
    assert court_resp.json()["documents"][0]["classification"]["label"] == "judicial_opinion"
