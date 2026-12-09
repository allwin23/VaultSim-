"""Integration test verifying reproducible evaluation runner outputs."""

from pathlib import Path

from evals.run_evals import run_evaluation


def test_evals_runner_produces_reports(tmp_path: Path):
    dataset = Path(__file__).resolve().parents[1] / "evals" / "datasets" / "legal_samples.jsonl"
    report = run_evaluation(dataset, tmp_path, live_llm=False)

    assert report["sample_count"] == 15
    assert (tmp_path / "latest.json").exists()
    assert (tmp_path / "latest.md").exists()
    assert report["summary"]["harness_protection"]["leak_violations"] == 0
    assert report["summary"]["latency_ms"]["overall_p95_ms"] >= 0.0
