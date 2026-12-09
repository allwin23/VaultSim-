"""Tests for the LangChain + LangGraph encrypted agentic harness and courtroom system."""

from app.services.langchain_courtroom import CourtroomMultiAgentSystem, EncryptedAgentHarness


def test_encrypted_harness_isolates_raw_pii_from_langchain_tools():
    harness = EncryptedAgentHarness(session_id="sess-harness-1")
    raw_doc = (
        "MUTUAL NON-DISCLOSURE AGREEMENT\n"
        "Signatory: Evelyn Carter\n"
        "Email: evelyn.carter@acme-legal.org\n"
        "SSN: 987-65-4321\n"
        "Penalty: $120,000.00 under Governing Law of Delaware."
    )
    info = harness.ingest_document(filename="nda.txt", raw_text=raw_doc)
    assert info["classification"]["label"] == "contract_nda"
    assert info["leak_scan"]["protected"] is True

    tools = harness.build_langchain_tools()
    files_list = tools["list_case_files"].invoke({})
    doc_text = tools["read_tokenized_document"].invoke({"file_id": "doc_1"})
    search_hits = tools["search_tokenized_evidence"].invoke({"query": "Governing Law"})

    for tool_output in (files_list, doc_text, search_hits):
        assert "Evelyn Carter" not in tool_output
        assert "evelyn.carter@acme-legal.org" not in tool_output
        assert "987-65-4321" not in tool_output

    assert "TOKEN_" in doc_text
    assert len(harness.tool_audit_log) == 3


def test_langchain_courtroom_multi_agent_workflow():
    system = CourtroomMultiAgentSystem(use_live_llm=False)
    docs = [
        {
            "filename": "motion.md",
            "text": (
                "# MOTION FOR SUMMARY JUDGMENT\n"
                "Case No. 26-CV-0042\n"
                "Plaintiff Marcus Vance (marcus.vance@example.com, SSN 321-54-9876) seeks $75,000.00 "
                "for breach of the Confidentiality Agreement."
            ),
        },
        {
            "filename": "notice.txt",
            "text": (
                "NOTICE OF SUBPOENA AND EXHIBIT A\n"
                "Chain of custody verified by Witness: Hannah Lin at 100 Market Street."
            ),
        },
    ]

    result = system.run_workflow(
        question="Does Plaintiff Marcus Vance establish breach without exposing sensitive records?",
        documents=docs,
        session_id="sess-courtroom-1",
    )

    assert len(result["documents"]) == 2
    assert [step["agent"] for step in result["agent_trace"]] == [
        "intake_analyst",
        "prosecutor",
        "defense",
        "judge",
    ]
    assert result["agent_trace"][0]["output"].startswith("[Intake Analyst]")
    assert result["agent_trace"][1]["output"].startswith("[Claimant Counsel]")
    assert result["agent_trace"][2]["output"].startswith("[Defense Counsel]")
    assert result["agent_trace"][3]["output"].startswith("[Presiding Judge]")
    assert result["protection"]["protected"] is True
    assert result["protection"]["protection_rate_pct"] == 100.0
    assert result["protection"]["entities_shielded"] >= 4
    assert "Marcus Vance" not in result["verdict"]
    assert "321-54-9876" not in result["verdict"]
    assert "marcus.vance@example.com" not in result["verdict"]
    assert len(result["tool_audit_log"]) >= 4
