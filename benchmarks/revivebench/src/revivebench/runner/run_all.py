"""Run a ReviveBench matrix and persist an auditable manifest."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Any

from ..schema import validate_dataset, validate_result
from .arm_a import DockerArm
from .arm_b_ledger import LedgerArm, load_ledger
from .arm_c import BareAgentArm
from .arm_d import ReviveOSArm
from .matrix import ArmContext, BenchmarkMatrix, environment_fingerprint, iso_now


def read_dataset(path: str | Path) -> list[dict[str, Any]]:
    dataset_path = Path(path)
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(dataset_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON at line {line_number}: {exc.msg}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"dataset line {line_number} must be an object")
        rows.append(value)
    validate_dataset(rows)
    return rows


def _source_dir(repo: str, source_root: Path | None) -> Path | None:
    if source_root is None:
        return None
    candidates = (source_root / repo, source_root / repo.replace("/", "__"), source_root / repo.rsplit("/", 1)[-1])
    return next((candidate for candidate in candidates if candidate.is_dir()), None)


def _run_id() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]


def _matrix(ledger_path: Path | None) -> BenchmarkMatrix:
    return BenchmarkMatrix(
        {"A": DockerArm(), "B": LedgerArm(load_ledger(ledger_path)), "C": BareAgentArm(), "D": ReviveOSArm()}
    )


def _manifest(
    run_id: str,
    dataset_path: Path,
    dataset_bytes: bytes,
    arms: list[str],
    fingerprint: dict[str, str],
    ledger_path: Path | None,
) -> dict[str, Any]:
    budgets = {
        arm: os.getenv(f"REVIVEBENCH_ARM_{arm}_BUDGET_USD", os.getenv("JOB_BUDGET_USD", "unset")) for arm in arms
    }
    inputs = {"dataset": hashlib.sha256(dataset_bytes).hexdigest()}
    if ledger_path is not None and ledger_path.is_file():
        inputs["arm_b_ledger"] = hashlib.sha256(ledger_path.read_bytes()).hexdigest()
    return {
        "run_id": run_id,
        "started_at": iso_now(),
        "code_version": fingerprint["commit_sha_of_reviveos"],
        "dataset": str(dataset_path.resolve()),
        "dataset_sha256": inputs["dataset"],
        "inputs_sha256": inputs,
        "arms": arms,
        "budgets_usd": budgets,
        "budget_usd": os.getenv("JOB_BUDGET_USD", "unset"),
        "host": fingerprint["host_spec"],
        "environment": fingerprint,
    }


def run(
    dataset: str | Path,
    arms: list[str],
    limit: int | None = None,
    out: str | Path = "results",
    dry_run: bool = False,
    *,
    source_root: str | Path | None = None,
    ledger: str | Path | None = None,
    timeout_seconds: float = 900.0,
) -> Path | dict[str, Any] | None:
    """Run selected arms and return the JSONL path.

    ``source_root`` is explicit. A metadata-only dataset never causes the runner
    to clone a repository behind the operator's back.
    """

    if not arms or any(arm not in "ABCD" or len(arm) != 1 for arm in arms) or len(set(arms)) != len(arms):
        raise ValueError("arms must be unique letters A-D")
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    dataset_path = Path(dataset)
    dataset_bytes = dataset_path.read_bytes()
    rows = read_dataset(dataset_path)
    if limit is not None:
        rows = rows[:limit]
    if not rows:
        raise ValueError("dataset is empty")

    fingerprint = environment_fingerprint()
    ledger_path = Path(ledger) if ledger is not None else None
    run_id = _run_id()
    plan = {
        "run_id": run_id,
        "dataset": str(dataset_path),
        "repos": [str(row["repo"]) for row in rows],
        "arms": arms,
        "limit": limit,
    }
    if dry_run:
        return plan

    output_dir = Path(out)
    output_dir.mkdir(parents=True, exist_ok=True)
    result_path = output_dir / f"{run_id}.jsonl"
    manifest_path = output_dir / f"{run_id}.manifest.json"
    manifest = _manifest(run_id, dataset_path, dataset_bytes, arms, fingerprint, ledger_path)
    manifest["finished_at"] = None
    source_root_path = Path(source_root) if source_root is not None else None
    matrix = _matrix(ledger_path)

    with result_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            for arm in arms:
                context = ArmContext(
                    row=row,
                    run_id=run_id,
                    output_dir=output_dir,
                    source_dir=_source_dir(str(row["repo"]), source_root_path),
                    timeout_seconds=timeout_seconds,
                    environment={"REVIVEBENCH_RUN_ID": run_id},
                )
                result = matrix.execute(arm, context)
                record = {
                    "run_id": run_id,
                    "ts": iso_now(),
                    "repo": row["repo"],
                    "arm": arm,
                    "outcome": result.outcome,
                    "metrics": result.metrics,
                    "environment_fingerprint": fingerprint,
                    "artifacts_ref": result.artifacts_ref,
                    "failures": result.failures,
                }
                validate_result(record)
                handle.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
    manifest["finished_at"] = iso_now()
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return result_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="revivebench run")
    parser.add_argument("dataset")
    parser.add_argument("--arms", default="ABCD")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--out", default="results")
    parser.add_argument("--source-root")
    parser.add_argument("--ledger")
    parser.add_argument("--timeout-seconds", type=float, default=900.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = run(
            args.dataset,
            list(args.arms),
            args.limit,
            args.out,
            args.dry_run,
            source_root=args.source_root,
            ledger=args.ledger,
            timeout_seconds=args.timeout_seconds,
        )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True) if isinstance(result, dict) else result)
    return 0


__all__ = ["main", "read_dataset", "run"]
