"""revive verify - capsule reproducibility acceptance (T-CAP-03).

Order is fixed:

    schema validate -> per-file sha256 -> rebuild -> behaviour rematch

Exit codes (documented, used by the CLI):
    0  everything requested passed
    1  behaviour drift (fingerprints no longer match)
    2  structural corruption OR rebuild failure

A structural failure always names the offending entry.  Verify never claims
reproducibility it did not observe. The default backend is Docker, and missing
Docker or required offline build material is reported as a rebuild failure.
"""

from __future__ import annotations

import inspect
import json
import shutil
import tarfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ..sandbox.port_impl import DockerExecutionPort
from . import layout
from .builder import verify_capsule_structure
from .layout import CapsuleLayoutError, check_entry_name

EXIT_OK = 0
EXIT_BEHAVIOR_DRIFT = 1
EXIT_CORRUPT = 2


@dataclass
class RebuildResult:
    ok: bool
    behavior_rematch: bool | None = None
    score_reproduced: float | None = None
    backend: str = ""
    error: str = ""
    detail: dict[str, Any] = field(default_factory=dict)


class Rebuilder(Protocol):
    name: str

    async def rebuild(self, capsule_dir: Path) -> RebuildResult: ...


def _read_json_mapping(path: Path, *, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{label} is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{label} must contain a JSON object")
    return value


def _extract_source_tar(archive_path: Path, destination: Path) -> list[str]:
    """Extract the capsule source archive without following links or escapes."""

    if not archive_path.is_file():
        raise ValueError("source.tar is missing from the capsule")
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    seen: set[str] = set()
    extracted: list[str] = []
    try:
        archive = tarfile.open(archive_path, mode="r:*")
    except (tarfile.TarError, OSError) as exc:
        raise ValueError(f"source.tar cannot be read: {exc}") from exc
    with archive:
        for member in archive.getmembers():
            try:
                check_entry_name(member.name)
            except CapsuleLayoutError as exc:
                raise ValueError(f"unsafe source.tar entry: {exc}") from exc
            if "." in member.name.split("/"):
                raise ValueError(f"unsafe source.tar entry: {member.name!r}")
            if member.name in seen:
                raise ValueError(f"duplicate source.tar entry: {member.name!r}")
            seen.add(member.name)
            target = (destination / member.name).resolve()
            try:
                target.relative_to(root)
            except ValueError as exc:
                raise ValueError(f"unsafe source.tar entry: {member.name!r}") from exc

            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise ValueError(f"unsupported source.tar entry type: {member.name!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            stream = archive.extractfile(member)
            if stream is None:  # pragma: no cover - defensive
                raise ValueError(f"source.tar entry is empty: {member.name!r}")
            with stream, target.open("wb") as output:
                shutil.copyfileobj(stream, output)
            extracted.append(member.name)
    return extracted


def _detect_package(source: Path) -> str | None:
    """Find the first importable package in the capsule source tree."""

    for base in (source / "src", source):
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if child.is_dir() and (child / "__init__.py").is_file() and not child.name.startswith("."):
                if child.name in {"tests", "test", "docs", "examples"}:
                    continue
                return child.name
    return None


def _apply_capsule_patches(capsule_dir: Path, source_dir: Path, manifest: dict[str, Any]) -> list[str]:
    patch_names = manifest.get("patches", [])
    if not isinstance(patch_names, list):
        raise ValueError("manifest patches must be a list")
    if not patch_names:
        return []

    from ..gitutil import run_git

    run_git(["init", "--quiet"], cwd=source_dir)
    applied: list[str] = []
    for raw_name in patch_names:
        name = str(raw_name)
        try:
            check_entry_name(name)
        except CapsuleLayoutError as exc:
            raise ValueError(f"unsafe manifest patch path: {exc}") from exc
        if not name.startswith(layout.PATCHES_DIR + "/"):
            raise ValueError(f"manifest patch must be under {layout.PATCHES_DIR}/: {name}")
        path = capsule_dir / name
        if not path.is_file():
            raise ValueError(f"manifest patch is missing: {name}")
        diff = path.read_text(encoding="utf-8")
        check = run_git(["apply", "--check", "--whitespace=nowarn"], cwd=source_dir, input_text=diff, check=False)
        if not check.ok:
            detail = (check.stderr or check.stdout).strip()[:400]
            raise ValueError(f"capsule patch does not apply ({name}): {detail}")
        result = run_git(["apply", "--whitespace=nowarn"], cwd=source_dir, input_text=diff, check=False)
        if not result.ok:
            detail = (result.stderr or result.stdout).strip()[:400]
            raise ValueError(f"capsule patch failed ({name}): {detail}")
        applied.append(name)
    return applied


def _recompute_capsule_score(manifest: dict[str, Any]) -> float | None:
    """Re-run the canonical score formula from the recorded component inputs."""

    score = manifest.get("score")
    components = score.get("components") if isinstance(score, dict) else None
    if not isinstance(components, dict):
        return None
    try:
        from ..scoring import compute_score

        behavior_value = (manifest.get("behavior") or {}).get("compatibility")
        behavior = None if behavior_value in {None, "null"} else float(behavior_value)
        result = compute_score(
            runtime_ok=float(components["runtime"]) / 100.0,
            deps_ratio=float(components["dependencies"]) / 100.0,
            build_ok=float(components["build"]) / 100.0,
            tests_pass_ratio=float(components["tests"]) / 100.0,
            behavior_compat=behavior,
            repro_verified=float(components["reproducibility"]) >= 100.0,
        )
    except (KeyError, TypeError, ValueError):
        return None
    return float(result.total)


class DockerCapsuleRebuilder:
    """Rebuild a capsule in a Docker sandbox and replay its behavior plan.

    The verifier never falls back to :class:`LocalExecutionPort`.  A missing
    Docker daemon is an explicit rebuild failure, because host execution would
    make a successful verification meaningless.
    """

    name = "docker"

    def __init__(self, *, timeout: float = 300.0, port_factory: Callable[..., Any] | None = None) -> None:
        self.timeout = max(float(timeout), 1.0)
        self.port_factory = port_factory or DockerExecutionPort

    async def rebuild(self, capsule_dir: Path) -> RebuildResult:
        port: Any = None
        source_dir = capsule_dir / ".revive-rebuild-source"
        artifacts_dir = capsule_dir / ".revive-rebuild-artifacts"
        docker_build_dir = capsule_dir / ".revive-rebuild-docker"
        try:
            genome = _read_json_mapping(capsule_dir / layout.GENOME, label=layout.GENOME)
            behavior_plan_data = _read_json_mapping(capsule_dir / layout.BEHAVIOR_PLAN, label=layout.BEHAVIOR_PLAN)
            fingerprints_data = _read_json_mapping(capsule_dir / layout.FINGERPRINTS, label=layout.FINGERPRINTS)

            from ..behavior.capture import BehaviorPlan, Fingerprint, capture
            from ..behavior.compare import compare
            from ..sandbox.dockerfile_template import render_dockerfile
            from ..sandbox.image_matrix import Unsupported, plan_image
            from ..sandbox.runner import StagePlan, run_stage

            behavior_plan = BehaviorPlan.from_mapping(behavior_plan_data)
            baseline = Fingerprint.from_mapping(fingerprints_data)
            baseline.validate()
            dependency_lock = (capsule_dir / layout.DEPENDENCIES_LOCK).read_text(encoding="utf-8")
            _extract_source_tar(capsule_dir / layout.SOURCE_TAR, source_dir)
            manifest = _read_json_mapping(capsule_dir / layout.MANIFEST, label=layout.MANIFEST)
            score_reproduced = _recompute_capsule_score(manifest)
            applied_patches = _apply_capsule_patches(capsule_dir, source_dir, manifest)
            image_plan = plan_image(genome)
            if isinstance(image_plan, Unsupported):
                raise ValueError(f"capsule genome is unsupported: {image_plan.reason}")
            dockerfile = capsule_dir / layout.DOCKERFILE
            if not dockerfile.is_file():
                raise ValueError(f"{layout.DOCKERFILE} is missing or empty")
            dockerfile_text = dockerfile.read_text(encoding="utf-8", errors="replace")
            if not dockerfile_text.strip() or dockerfile_text != render_dockerfile(image_plan):
                raise ValueError(f"{layout.DOCKERFILE} does not match the supported generated environment")

            artifacts_dir.mkdir(parents=True, exist_ok=True)
            docker_build_dir.mkdir(parents=True, exist_ok=True)
            provenance: dict[str, Any] = {}
            provenance_path = capsule_dir / layout.METADATA_PROVENANCE
            if provenance_path.is_file():
                provenance = _read_json_mapping(provenance_path, label=layout.METADATA_PROVENANCE)
            raw_job_id = str(provenance.get("job_id") or "verify")
            job_id = "verify-" + "".join(char if char.isalnum() or char in "-_" else "-" for char in raw_job_id)

            port = self.port_factory(
                workspace=source_dir,
                job_id=job_id,
                artifacts_dir=artifacts_dir,
                base_dir=docker_build_dir,
                build_network_mode="none",
                dependency_lock=dependency_lock,
            )
            handle = await port.ensure_env(genome)
            stage_plan = StagePlan(
                package_name=_detect_package(source_dir) or "",
                tests_dir="tests",
                build_argv=["python", "-m", "pip", "install", "--no-build-isolation", "-e", "."],
                test_argv=["python", "-m", "pytest", "-x", "-q"],
                timeout=self.timeout,
                tests_timeout=self.timeout,
            )
            build_result = await run_stage(handle, "build", stage_plan)
            if not build_result.ok:
                return RebuildResult(
                    ok=False,
                    backend=self.name,
                    error="Docker rebuild build stage failed",
                    detail={"build": build_result.to_dict()},
                )
            test_result = await run_stage(handle, "test", stage_plan)
            if not test_result.ok:
                return RebuildResult(
                    ok=False,
                    backend=self.name,
                    error="Docker rebuild test stage failed",
                    detail={"build": build_result.to_dict(), "test": test_result.to_dict()},
                )

            if not behavior_plan.cases:
                return RebuildResult(
                    ok=True,
                    behavior_rematch=None,
                    score_reproduced=score_reproduced,
                    backend=self.name,
                    detail={
                        "patches_applied": applied_patches,
                        "build": build_result.to_dict(),
                        "test": test_result.to_dict(),
                        "behavior": "no behavior cases in behavior plan",
                    },
                )

            after = await capture(handle, behavior_plan)
            tolerances = {case.id: case.tolerance for case in behavior_plan.cases}
            behavior = compare(baseline, after, tolerances=tolerances)
            return RebuildResult(
                ok=True,
                behavior_rematch=behavior.compatibility == 1.0,
                score_reproduced=score_reproduced,
                backend=self.name,
                detail={
                    "patches_applied": applied_patches,
                    "build": build_result.to_dict(),
                    "test": test_result.to_dict(),
                    "behavior": behavior.to_dict(),
                    "fingerprint": after.to_dict(),
                },
            )
        except Exception as exc:
            return RebuildResult(
                ok=False,
                backend=self.name,
                error=f"Docker rebuild unavailable or failed: {exc}",
                detail={"exception": type(exc).__name__},
            )
        finally:
            if port is not None:
                closer = getattr(port, "close", None)
                if callable(closer):
                    result = closer()
                    if inspect.isawaitable(result):
                        await result


@dataclass
class VerifyReport:
    capsule: str
    manifest_ok: bool
    digests_ok: bool
    docker_rebuild_ok: bool | None
    behavior_rematch: bool | None
    score_reproduced: float | None
    exit_code: int
    verified: bool
    errors: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    bad_entries: list[str] = field(default_factory=list)
    rebuild_backend: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "capsule": self.capsule,
            "manifest_ok": self.manifest_ok,
            "digests_ok": self.digests_ok,
            "docker_rebuild_ok": self.docker_rebuild_ok,
            "behavior_rematch": self.behavior_rematch,
            "score_reproduced": self.score_reproduced,
            "exit_code": self.exit_code,
            "verified": self.verified,
            "errors": list(self.errors),
            "missing": list(self.missing),
            "bad_entries": list(self.bad_entries),
            "rebuild_backend": self.rebuild_backend,
        }


def extract_capsule(path: str | Path, destination: str | Path) -> dict[str, Path]:
    """Safely extract every file of a capsule into destination."""

    dest = Path(destination)
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    extracted: dict[str, Path] = {}
    with tarfile.open(path, mode="r:gz") as archive:
        for member in archive.getmembers():
            try:
                check_entry_name(member.name)
            except CapsuleLayoutError as exc:
                raise ValueError(f"unsafe capsule entry: {exc}") from exc
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError(f"unsupported capsule entry type: {member.name!r}")
            target = (dest / member.name).resolve()
            try:
                target.relative_to(root)
            except ValueError as exc:
                raise ValueError(f"unsafe capsule entry: {member.name!r}") from exc
            if member.name in extracted:
                raise ValueError(f"duplicate capsule entry: {member.name!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:  # pragma: no cover - defensive
                continue
            with source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
            extracted[member.name] = target
    return extracted


async def verify(
    capsule: str | Path,
    *,
    rebuilder: Rebuilder | None = None,
    score_recompute: Callable[[dict[str, Any]], float | None] | None = None,
) -> VerifyReport:
    """Verify a capsule end to end."""

    structural = verify_capsule_structure(capsule)
    report = VerifyReport(
        capsule=str(capsule),
        manifest_ok=bool(structural.get("manifest_ok")),
        digests_ok=bool(structural.get("digests_ok")),
        docker_rebuild_ok=None,
        behavior_rematch=None,
        score_reproduced=None,
        exit_code=EXIT_OK,
        verified=False,
        errors=list(structural.get("errors", [])),
        missing=list(structural.get("missing", [])),
        bad_entries=list(structural.get("bad_entries", [])),
    )
    if not report.manifest_ok or not report.digests_ok or report.missing:
        report.exit_code = EXIT_CORRUPT
        report.verified = False
        return report

    if rebuilder is None:
        rebuilder = DockerCapsuleRebuilder()

    report.rebuild_backend = getattr(rebuilder, "name", type(rebuilder).__name__)
    from ..sandbox.executor import sandbox_tmpdir

    workdir = sandbox_tmpdir("revive-verify-")
    try:
        extract_capsule(capsule, workdir)
        result: RebuildResult = await rebuilder.rebuild(workdir)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    report.docker_rebuild_ok = result.ok
    report.behavior_rematch = result.behavior_rematch
    report.score_reproduced = result.score_reproduced
    if not result.ok:
        report.exit_code = EXIT_CORRUPT
        report.errors.append(result.error or "rebuild failed")
        report.verified = False
        return report
    if score_recompute is not None:
        manifest = structural.get("manifest") or {}
        reproduced = score_recompute(manifest)
        if reproduced is not None:
            report.score_reproduced = reproduced
    manifest = structural.get("manifest") or {}
    reproduced = report.score_reproduced
    expected_score = (manifest.get("score") or {}).get("total")
    if reproduced is not None and expected_score is not None:
        try:
            mismatch = abs(float(reproduced) - float(expected_score)) > 0.01
        except (TypeError, ValueError):
            mismatch = True
        if mismatch:
            report.exit_code = EXIT_CORRUPT
            report.errors.append(f"score mismatch: manifest={expected_score!r} reproduced={reproduced!r}")
            report.verified = False
            return report
    if result.behavior_rematch is None:
        report.exit_code = EXIT_CORRUPT
        report.errors.append("behavior rematch unavailable: rebuild did not reproduce behaviour")
        report.verified = False
        return report
    if result.behavior_rematch is False:
        report.exit_code = EXIT_BEHAVIOR_DRIFT
        report.verified = False
        return report
    report.verified = True
    report.exit_code = EXIT_OK
    return report


__all__ = [
    "EXIT_OK",
    "EXIT_BEHAVIOR_DRIFT",
    "EXIT_CORRUPT",
    "DockerCapsuleRebuilder",
    "RebuildResult",
    "Rebuilder",
    "VerifyReport",
    "extract_capsule",
    "verify",
]
