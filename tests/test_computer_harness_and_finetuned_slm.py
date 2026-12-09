"""Tests for fine-tuned PyTorch SLM and whole encrypted computer-use agentic harness."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.computer_agent_harness import (
    EncryptedComputerAgentSystem,
    EncryptedComputerHarness,
)
from app.services.finetuned_slm import get_finetuned_slm_runner
from app.services.slm_sanitizer import CompactSLMSanitizer


def test_finetuned_pytorch_slm_loads_and_detects_unseen_entities():
    runner = get_finetuned_slm_runner()
    assert runner.is_available() is True
    meta = runner.model_metadata()
    assert meta["loaded"] is True
    assert meta["model_version"] == "2.0.0-finetuned"

    sample = (
        "Plaintiff Clara Oswald (clara.oswald@unseen.org, SSN 999-88-7766) "
        "submitted key sk_live_unseen9988xyz1 for $42,500.00 settlement."
    )
    entities = runner.predict_entities(sample)
    detected_texts = " ".join(e["text"] for e in entities)
    assert "999-88-7766" in detected_texts
    assert "clara.oswald@unseen.org" in detected_texts

    sanitizer = CompactSLMSanitizer(use_finetuned_model=True)
    res = sanitizer.sanitize(sample, session_id="slm-test", use_llm=False)
    assert res.engine == "vaultsim-finetuned-pytorch-slm"
    assert res.leak_scan["protected"] is True
    assert "999-88-7766" not in res.sanitized_text
    assert "sk_live_unseen9988xyz1" not in res.sanitized_text


def test_encrypted_computer_harness_blocks_traversal_secrets_and_sanitizes_shell(tmp_path: Path):
    # Create sandbox workspace with legal filing, config with secret, and blocked .env file
    (tmp_path / "filing.txt").write_text(
        "MOTION TO DISMISS\nPlaintiff Victor Stone\nEmail: victor@stone.org\nSSN: 321-65-0987\n",
        encoding="utf-8",
    )
    (tmp_path / "app_log.txt").write_text(
        "INFO auth user=Victor Stone api_key=sk_live_secretlog9988a phone=(415) 555-0190\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text("MASTER_KEY=super_secret_env_value\n", encoding="utf-8")

    harness = EncryptedComputerHarness(session_id="comp-test-1", workspace_root=tmp_path)
    tools = harness.build_computer_tools()

    # 1. Path traversal must be blocked
    trav = json.loads(tools["computer_read_file"].invoke({"rel_path": "../../etc/passwd"}))
    assert trav["blocked"] is True

    # 2. Sensitive credential file (.env) must be blocked
    env_read = tools["computer_read_file"].invoke({"rel_path": ".env"})
    assert "BLOCKED_BY_HARNESS_POLICY" in env_read
    assert "super_secret_env_value" not in env_read

    # 3. Shell injection metacharacters & non-allowlisted commands must be blocked
    bad_cmd = json.loads(tools["computer_run_command"].invoke({"command": "ls -la | cat .env"}))
    assert bad_cmd["blocked"] is True
    rm_cmd = json.loads(tools["computer_run_command"].invoke({"command": "rm -rf filing.txt"}))
    assert rm_cmd["blocked"] is True

    # 4. Allowlisted OS command (`cat app_log.txt`) encrypts stdout through fine-tuned SLM
    cat_res = json.loads(tools["computer_run_command"].invoke({"command": "cat app_log.txt"}))
    assert cat_res["protected"] is True
    assert "sk_live_secretlog9988a" not in cat_res["tokenized_output"]
    assert "415" not in cat_res["tokenized_output"]
    assert "TOKEN_" in cat_res["tokenized_output"]

    # 5. Grep across disk sanitizes matching lines
    grep_res = json.loads(tools["computer_grep_files"].invoke({"query": "victor"}))
    assert len(grep_res) >= 1
    assert "321-65-0987" not in json.dumps(grep_res)
    assert "victor@stone.org" not in json.dumps(grep_res)

    # 6. Writing raw leaked PII back to disk must be blocked; writing tokenized output succeeds
    raw_write = json.loads(
        tools["computer_write_file"].invoke(
            {"rel_path": "outputs/leak.md", "content": "Leaked SSN 321-65-0987"}
        )
    )
    assert raw_write["blocked"] is True

    safe_write = json.loads(
        tools["computer_write_file"].invoke(
            {"rel_path": "outputs/clean.md", "content": "Verified tokenized summary."}
        )
    )
    assert safe_write["written"] is True
    assert (tmp_path / "outputs" / "clean.md").exists()


def test_encrypted_computer_agent_system_end_to_end(tmp_path: Path):
    (tmp_path / "contract.txt").write_text(
        "CONFIDENTIALITY AGREEMENT\nSignatory: Diana Prince\n"
        "Email: diana@themyscira.org\nPenalty: $90,000.00\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text("SECRET_TOKEN=sk_live_hidden123456\n", encoding="utf-8")

    system = EncryptedComputerAgentSystem()
    res = system.run_computer_task(
        task="Inspect workspace contract obligations and verify zero credential exposure.",
        workspace_root=tmp_path,
        session_id="comp-e2e-1",
        shell_command="ls -la",
        write_report=True,
    )

    assert res["external_api_used"] is False
    assert res["slm_model"]["loaded"] is True
    assert res["protection"]["protected"] is True
    assert res["protection"]["protection_rate_pct"] == 100.0
    assert "diana@themyscira.org" not in res["verdict"]
    assert "sk_live_hidden123456" not in res["verdict"]
    assert res["written_artifact"] == "outputs/computer_courtroom_report.md"
    assert (tmp_path / "outputs" / "computer_courtroom_report.md").exists()
    assert len(res["agent_trace"]) == 4


def test_api_computer_execute_endpoint():
    client = TestClient(app)
    resp = client.post(
        "/api/computer/execute",
        headers={"X-Session-ID": "comp-api-1"},
        json={
            "task": "List files in evals/datasets and summarize protected structure.",
            "workspace_subdir": "evals/datasets",
            "target_files": ["legal_samples.jsonl"],
            "shell_command": "wc -l legal_samples.jsonl",
            "write_report": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["external_api_used"] is False
    assert body["protection"]["protected"] is True
    assert len(body["agent_trace"]) == 4
