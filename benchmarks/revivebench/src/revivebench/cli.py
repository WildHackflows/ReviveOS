from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import probe, report, runner


def _read_rows(path: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"dataset line {line_number} must be an object")
        rows.append(value)
    return rows


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="revivebench")
    s = p.add_subparsers(dest="cmd", required=True)
    q = s.add_parser("discover")
    q.add_argument("--topic", required=True)
    q.add_argument("--since", required=True)
    q.add_argument("--until", required=True)
    q.add_argument("--out", default="candidates.jsonl")
    q = s.add_parser("run")
    q.add_argument("dataset")
    q.add_argument("--arms", default="ABCD")
    q.add_argument("--limit", type=int)
    q.add_argument("--out", default="results")
    q.add_argument("--source-root")
    q.add_argument("--ledger")
    q.add_argument("--timeout-seconds", type=float, default=900.0)
    q.add_argument("--dry-run", action="store_true")
    q = s.add_parser("report")
    q.add_argument("--run", required=True)
    q.add_argument("--run-id")
    q.add_argument("--out", required=True)
    q = s.add_parser("validate")
    q.add_argument("dataset")
    a = p.parse_args()
    if a.cmd == "discover":
        return probe.main(["--topic", a.topic, "--since", a.since, "--until", a.until, "--out", a.out])
    if a.cmd == "run":
        args = [a.dataset, "--arms", a.arms]
        if a.limit is not None:
            args += ["--limit", str(a.limit)]
        if a.source_root:
            args += ["--source-root", a.source_root]
        if a.ledger:
            args += ["--ledger", a.ledger]
        args += ["--timeout-seconds", str(a.timeout_seconds)]
        if a.dry_run:
            args.append("--dry-run")
        args += ["--out", a.out]
        return runner.main(args)
    if a.cmd == "report":
        return report.main([a.run, "--run-id", a.run_id, "--out", a.out] if a.run_id else [a.run, "--out", a.out])
    if a.cmd == "validate":
        from .schema import validate_dataset

        rows = _read_rows(a.dataset)
        validate_dataset(rows)
        counts = Counter(reason for row in rows for reason in row["death_reasons"])
        summary = ", ".join(f"{key}={counts.get(key, 0)}" for key in [f"R{i:02d}" for i in range(1, 9)])
        print(f"validated {len(rows)} entries; {summary}")
        return 0
    raise AssertionError(f"unhandled subcommand {a.cmd!r}")


if __name__ == "__main__":
    main()
