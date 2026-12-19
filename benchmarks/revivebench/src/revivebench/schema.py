import json
import re
from pathlib import Path
from typing import Any

DATA_FIELDS = {
    "repo",
    "commit_pinned",
    "license",
    "stars_at_pin",
    "last_activity",
    "death_reasons",
    "size_mb",
    "has_tests",
    "has_ci",
    "has_dockerfile",
    "python_requires_evidence",
    "notes",
}
RESULT_FIELDS = {
    "run_id",
    "ts",
    "repo",
    "arm",
    "outcome",
    "metrics",
    "environment_fingerprint",
    "artifacts_ref",
    "failures",
}
_DEATH_REASONS = {f"R{i:02d}" for i in range(1, 9)}


def load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate_entry(x: Any) -> bool:
    if not isinstance(x, dict):
        raise ValueError("dataset entry must be an object")
    missing = DATA_FIELDS - set(x)
    if missing:
        raise ValueError("missing fields: " + ", ".join(sorted(missing)))
    if set(x) != DATA_FIELDS:
        raise ValueError("unexpected fields: " + ", ".join(sorted(set(x) - DATA_FIELDS)))
    for field in ("repo", "commit_pinned", "license", "last_activity", "notes"):
        if not isinstance(x[field], str) or not x[field].strip():
            raise ValueError(f"{field} must be a non-empty string")
    if not re.fullmatch(r"[^/\\\s]+/[^/\\\s]+", x["repo"]):
        raise ValueError("repo must be owner/name")
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", x["commit_pinned"]):
        raise ValueError("commit_pinned must be a hexadecimal commit id")
    if type(x["stars_at_pin"]) is not int or x["stars_at_pin"] < 0:
        raise ValueError("stars_at_pin must be a non-negative integer")
    if not isinstance(x["last_activity"], str) or not x["last_activity"].strip():
        raise ValueError("last_activity must be a non-empty string")
    if (
        not isinstance(x["death_reasons"], list)
        or not x["death_reasons"]
        or any(not isinstance(reason, str) or reason not in _DEATH_REASONS for reason in x["death_reasons"])
    ):
        raise ValueError("death_reasons must contain R01-R08 codes")
    if len(x["death_reasons"]) != len(set(x["death_reasons"])):
        raise ValueError("death_reasons must not contain duplicates")
    if type(x["size_mb"]) not in (int, float) or x["size_mb"] < 0:
        raise ValueError("size_mb must be a non-negative number")
    for field in ("has_tests", "has_ci", "has_dockerfile"):
        if type(x[field]) is not bool:
            raise ValueError(f"{field} must be a boolean")
    if not isinstance(x["python_requires_evidence"], str):
        raise ValueError("python_requires_evidence must be a string")
    return True


def validate_dataset(rows: Any) -> bool:
    if not isinstance(rows, list) or not rows:
        raise ValueError("dataset is empty")
    repos, commits = set(), set()
    for row in rows:
        validate_entry(row)
        repo = row["repo"].casefold()
        commit = (repo, row["commit_pinned"].lower())
        if repo in repos:
            raise ValueError(f"duplicate repo: {row['repo']}")
        if commit in commits:
            raise ValueError(f"duplicate repo/commit: {row['repo']}@{row['commit_pinned']}")
        repos.add(repo)
        commits.add(commit)
    return True


def validate_result(x: Any) -> bool:
    if not isinstance(x, dict):
        raise ValueError("result must be an object")
    missing = RESULT_FIELDS - set(x)
    if missing:
        raise ValueError("missing fields: " + ", ".join(sorted(missing)))
    if set(x) != RESULT_FIELDS:
        raise ValueError("unexpected result fields")
    for field in ("run_id", "ts", "repo"):
        if not isinstance(x[field], str) or not x[field].strip():
            raise ValueError(f"{field} must be a non-empty string")
    if x["arm"] not in ("A", "B", "C", "D"):
        raise ValueError("arm must be A-D")
    if x["outcome"] not in ("pending", "succeeded", "failed"):
        raise ValueError("invalid outcome")
    if not isinstance(x["metrics"], dict) or not isinstance(x["environment_fingerprint"], dict):
        raise ValueError("metrics and environment_fingerprint must be objects")
    if x["artifacts_ref"] is not None and not isinstance(x["artifacts_ref"], str):
        raise ValueError("artifacts_ref must be a string or null")
    if not isinstance(x["failures"], list) or any(not isinstance(item, dict) for item in x["failures"]):
        raise ValueError("failures must be a list of objects")
    for failure in x["failures"]:
        if not isinstance(failure.get("stage"), str) or not isinstance(failure.get("error_signature"), str):
            raise ValueError("failure objects require stage and error_signature strings")
    return True
