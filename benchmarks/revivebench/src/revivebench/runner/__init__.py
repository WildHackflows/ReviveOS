"""Four-arm ReviveBench runner.

The package keeps orchestration separate from each arm. A run always writes one
result row per ``dataset x arm`` pair, including failures, so a report can never
mistake a skipped case for a success.
"""

from .matrix import ArmContext, ArmResult, BenchmarkArm, BenchmarkMatrix, env, environment_fingerprint
from .run_all import main, read_dataset, run

__all__ = [
    "ArmContext",
    "ArmResult",
    "BenchmarkArm",
    "BenchmarkMatrix",
    "env",
    "environment_fingerprint",
    "main",
    "read_dataset",
    "run",
]
