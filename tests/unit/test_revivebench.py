import json

import pytest
from revivebench.report import render
from revivebench.runner import run
from revivebench.schema import validate_dataset, validate_entry, validate_result


def entry(repo="owner/project", commit="a" * 40):
    return {
        "repo": repo,
        "commit_pinned": commit,
        "license": "MIT",
        "stars_at_pin": 0,
        "last_activity": "2025-01-01T00:00:00Z",
        "death_reasons": ["R01"],
        "size_mb": 1.25,
        "has_tests": True,
        "has_ci": False,
        "has_dockerfile": False,
        "python_requires_evidence": "pyproject.toml",
        "notes": "verified fixture",
    }


def test_empty_dataset_rejected(tmp_path):
    path = tmp_path / "empty.jsonl"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        run(path, ["A"], out=tmp_path / "results")


def test_dataset_types_and_duplicates_rejected():
    malformed = entry()
    malformed["stars_at_pin"] = True
    with pytest.raises(ValueError, match="stars_at_pin"):
        validate_entry(malformed)
    with pytest.raises(ValueError, match="duplicate repo"):
        validate_dataset([entry(), entry(commit="b" * 40)])


def test_result_schema_strong_types():
    result = {
        "run_id": "run1",
        "ts": "2026-01-01T00:00:00Z",
        "repo": "owner/project",
        "arm": "A",
        "outcome": "failed",
        "metrics": {},
        "environment_fingerprint": {},
        "artifacts_ref": None,
        "failures": [{"stage": "execution", "error_signature": "not_implemented"}],
    }
    assert validate_result(result)
    result["metrics"] = []
    with pytest.raises(ValueError, match="metrics"):
        validate_result(result)


def test_unimplemented_arms_fail_with_complete_manifest(tmp_path):
    data = tmp_path / "dataset.jsonl"
    data.write_text(json.dumps(entry()) + "\n", encoding="utf-8")
    output = run(data, ["A", "C"], out=tmp_path / "results")
    records = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert [row["outcome"] for row in records] == ["failed", "failed"]
    assert all(row["failures"][0]["error_signature"] == "not_implemented" for row in records)
    manifest = json.loads(output.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset_sha256"]
    assert manifest["code_version"]
    assert manifest["host"]
    assert manifest["arms"] == ["A", "C"]
    assert "budget_usd" in manifest


def test_report_resolves_run_id_and_shows_untested(tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    (results / "run123.jsonl").write_text(
        json.dumps({"run_id": "run123", "arm": "A", "outcome": "failed"}) + "\n", encoding="utf-8"
    )
    report = render(results, "run123")
    assert "failed: 1" in report
    # An untested arm renders "未测" in both the outcome and time-to-recovery cells.
    assert report.count("未测") == 6
