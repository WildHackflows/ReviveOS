"""Arm D, the configured ReviveOS full pipeline command."""

from __future__ import annotations

import os
import shlex

from .matrix import ArmContext, ArmResult, run_command


def configured_command(arm: str, context: ArmContext) -> list[str] | None:
    template = os.getenv(f"REVIVEBENCH_ARM_{arm}_COMMAND", "").strip()
    if not template:
        return None
    values = {"repo": context.repo, "source": str(context.source_dir or ""), "run_id": context.run_id}
    return shlex.split(template.format(**values), posix=True)


class ReviveOSArm:
    name = "D"

    def run(self, context: ArmContext) -> ArmResult:
        command = configured_command("D", context)
        if command is None:
            return ArmResult.failed("execution", "not_implemented")
        source = context.source_dir
        if source is None:
            return ArmResult.failed("execution", "not_implemented")
        return run_command(
            command,
            cwd=source,
            timeout_seconds=context.timeout_seconds,
            env={"JOB_BUDGET_USD": os.getenv("REVIVEBENCH_ARM_D_BUDGET_USD", "unset"), **context.environment},
        )


__all__ = ["ReviveOSArm", "configured_command"]
