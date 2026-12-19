"""Arm C, an explicitly configured bare agent command."""

from __future__ import annotations

import os

from .arm_d import configured_command
from .matrix import ArmContext, ArmResult, run_command


class BareAgentArm:
    name = "C"

    def run(self, context: ArmContext) -> ArmResult:
        command = configured_command("C", context)
        if command is None:
            return ArmResult.failed("execution", "not_implemented")
        source = context.source_dir
        if source is None:
            return ArmResult.failed("execution", "not_implemented")
        return run_command(
            command,
            cwd=source,
            timeout_seconds=context.timeout_seconds,
            env={"JOB_BUDGET_USD": os.getenv("REVIVEBENCH_ARM_C_BUDGET_USD", "unset"), **context.environment},
        )


__all__ = ["BareAgentArm"]
