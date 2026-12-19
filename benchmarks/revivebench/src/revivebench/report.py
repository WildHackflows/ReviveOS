"""Deterministic HTML reporting for ReviveBench results."""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any


def _load_rows(path: Path, run_id: str | None) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if isinstance(row, dict) and (run_id is None or row.get("run_id") == run_id):
            rows.append(row)
    return rows


def _manifest(path: Path, run_id: str | None) -> dict[str, Any]:
    if run_id is None:
        return {}
    manifest = path / f"{run_id}.manifest.json" if path.is_dir() else path.with_name(f"{run_id}.manifest.json")
    if not manifest.is_file():
        return {}
    value = json.loads(manifest.read_text(encoding="utf-8"))
    return value if isinstance(value, dict) else {}


def render(src: str | Path, run_id: str | None = None) -> str:
    """Render results and manifest data without using render-time timestamps."""

    source = Path(src)
    result_path = source / f"{run_id}.jsonl" if source.is_dir() and run_id else source
    rows = _load_rows(result_path, run_id)
    actual_run_id = run_id or (str(rows[0].get("run_id")) if rows else None)
    manifest = _manifest(source if source.is_dir() else result_path.parent, actual_run_id)
    arms = ("A", "B", "C", "D")
    counts = {arm: [row for row in rows if row.get("arm") == arm] for arm in arms}
    header = html.escape(str(manifest.get("run_id") or actual_run_id or ""))
    started = html.escape(str(manifest.get("started_at") or ""))
    out = [
        "<!doctype html><meta charset='utf-8'><title>ReviveBench report</title>",
        f"<h1>ReviveBench</h1><p>run_id={header} started_at={started}</p>",
        "<table><tr><th>Arm</th><th>Outcome</th><th>n</th><th>Time-to-Recovery</th></tr>",
    ]
    for arm in arms:
        arm_rows = counts[arm]
        if not arm_rows:
            outcome = "未测"
            elapsed = "未测"
        else:
            outcome_counts: dict[str, int] = {}
            elapsed_values: list[float] = []
            for row in arm_rows:
                value = str(row.get("outcome", "unknown"))
                outcome_counts[value] = outcome_counts.get(value, 0) + 1
                metrics = row.get("metrics")
                candidate = metrics.get("elapsed_seconds") if isinstance(metrics, dict) else None
                if isinstance(candidate, (int, float)):
                    elapsed_values.append(float(candidate))
            outcome = ", ".join(f"{key}: {outcome_counts[key]}" for key in sorted(outcome_counts))
            elapsed = f"{sum(elapsed_values) / len(elapsed_values):.3f}s" if elapsed_values else "未记录"
        out.append(
            f"<tr><td>{arm}</td><td>{html.escape(outcome)}</td><td>n={len(arm_rows)}</td>"
            f"<td>{html.escape(elapsed)}</td></tr>"
        )
    out.append("</table>")
    return "".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="revivebench report")
    parser.add_argument("src", nargs="?")
    parser.add_argument("--run")
    parser.add_argument("--run-id")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    source = args.src or args.run
    if not source:
        parser.error("a results path or --run path is required")
    Path(args.out).write_text(render(source, args.run_id), encoding="utf-8", newline="\n")
    return 0
