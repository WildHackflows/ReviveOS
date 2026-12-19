"""Arm B, a manually recorded repair ledger."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .matrix import ArmContext, ArmResult


def load_ledger(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None or not path.is_file():
        return {}
    rows: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict) or not isinstance(value.get("repo"), str):
            raise ValueError("arm B ledger rows require a repo")
        rows[value["repo"].casefold()] = value
    return rows


class LedgerArm:
    name = "B"

    def __init__(self, ledger: dict[str, dict[str, Any]] | None = None) -> None:
        self.ledger = ledger or {}

    def run(self, context: ArmContext) -> ArmResult:
        row = self.ledger.get(context.repo.casefold())
        if row is None:
            return ArmResult.failed("execution", "not_implemented")
        outcome = row.get("outcome")
        if outcome not in {"succeeded", "failed"}:
            return ArmResult.failed("ledger", "invalid_ledger_outcome")
        metrics = {key: value for key, value in row.items() if key not in {"repo", "outcome", "notes"}}
        return ArmResult(outcome=outcome, metrics=metrics)


__all__ = ["LedgerArm", "load_ledger"]
