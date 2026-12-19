"""Arm A, a repository's declared Docker build."""

from __future__ import annotations

from .matrix import ArmContext, ArmResult, run_command


class DockerArm:
    name = "A"

    def run(self, context: ArmContext) -> ArmResult:
        source = context.source_dir
        if source is None:
            return ArmResult.failed("execution", "not_implemented")
        if not (source / "Dockerfile").is_file():
            return ArmResult.failed("execution", "dockerfile_missing")
        image = f"revivebench-{context.run_id.lower()}-{context.repo.replace('/', '-')[:40]}"
        return run_command(
            ["docker", "build", "--pull=false", "--tag", image, str(source)],
            cwd=source,
            timeout_seconds=context.timeout_seconds,
            env=context.environment,
        )


__all__ = ["DockerArm"]
