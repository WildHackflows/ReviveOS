"""Shared execution types for the ReviveBench arms."""

from __future__ import annotations

import datetime as dt
import os
import platform
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


def iso_now() -> str:
    """RFC3339 UTC timestamp; used in result rows and manifests."""
    return dt.datetime.now(dt.UTC).isoformat()


def _command_version(command: list[str]) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    output = (result.stdout or result.stderr).strip().splitlines()
    return output[0] if output else "unavailable"


def _reviveos_commit() -> str:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return result.stdout.strip() or "unknown"


def environment_fingerprint() -> dict[str, str]:
    """Return the non-secret host facts written to every result row."""

    return {
        "docker_version": _command_version(["docker", "--version"]),
        "host_spec": platform.platform(),
        "commit_sha_of_reviveos": _reviveos_commit(),
        "llm_provider_model_redacted": os.getenv("LLM_PROVIDER_MODEL", "redacted"),
    }


env = environment_fingerprint


@dataclass(frozen=True)
class ArmContext:
    """Inputs shared by one arm execution."""

    row: dict[str, Any]
    run_id: str
    output_dir: Path
    source_dir: Path | None = None
    timeout_seconds: float = 900.0
    environment: dict[str, str] = field(default_factory=dict)

    @property
    def repo(self) -> str:
        return str(self.row["repo"])


@dataclass(frozen=True)
class ArmResult:
    """Normalized result returned by every benchmark arm."""

    outcome: str
    metrics: dict[str, Any] = field(default_factory=dict)
    artifacts_ref: str | None = None
    failures: list[dict[str, str]] = field(default_factory=list)

    @classmethod
    def failed(cls, stage: str, error_signature: str, **metrics: Any) -> ArmResult:
        return cls(
            outcome="failed",
            metrics=metrics,
            failures=[{"stage": stage, "error_signature": error_signature}],
        )


class BenchmarkArm(Protocol):
    name: str

    def run(self, context: ArmContext) -> ArmResult: ...


def run_command(
    command: list[str],
    *,
    cwd: Path,
    timeout_seconds: float,
    env: dict[str, str] | None = None,
) -> ArmResult:
    """Run an arm command and turn process outcomes into a stable result."""

    started = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            env={**os.environ, **(env or {})},
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except FileNotFoundError:
        return ArmResult.failed("execution", "command_not_found", command=command)
    except subprocess.TimeoutExpired as exc:
        return ArmResult.failed(
            "execution",
            "timeout",
            elapsed_seconds=round(time.monotonic() - started, 3),
            timeout_seconds=timeout_seconds,
            stdout_tail=str(exc.stdout or "")[-400:],
            stderr_tail=str(exc.stderr or "")[-400:],
        )
    except OSError as exc:
        return ArmResult.failed("execution", type(exc).__name__.lower())

    elapsed = round(time.monotonic() - started, 3)
    metrics = {
        "elapsed_seconds": elapsed,
        "exit_code": completed.returncode,
        "stdout_bytes": len(completed.stdout.encode()),
        "stderr_bytes": len(completed.stderr.encode()),
    }
    if completed.returncode == 0:
        return ArmResult(outcome="succeeded", metrics=metrics)
    return ArmResult.failed(
        "execution",
        f"exit_{completed.returncode}",
        **metrics,
        stdout_tail=completed.stdout[-400:],
        stderr_tail=completed.stderr[-400:],
    )


class BenchmarkMatrix:
    """Dispatch an arm name to an injected or built-in implementation."""

    def __init__(self, arms: dict[str, BenchmarkArm]) -> None:
        self.arms = dict(arms)

    def execute(self, arm: str, context: ArmContext) -> ArmResult:
        implementation = self.arms.get(arm)
        if implementation is None:
            return ArmResult.failed("dispatch", "unknown_arm")
        try:
            return implementation.run(context)
        except Exception as exc:  # noqa: BLE001 - every case must leave a result row
            return ArmResult.failed("execution", type(exc).__name__.lower())


__all__ = [
    "ArmContext",
    "ArmResult",
    "BenchmarkArm",
    "BenchmarkMatrix",
    "env",
    "environment_fingerprint",
    "run_command",
]
