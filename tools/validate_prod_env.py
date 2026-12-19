"""Validate populated Compose and application env files without printing secrets."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api" / "src"))
from revive_api.config_check import ConfigurationError, ensure_prod

_COMPOSE_REQUIRED = (
    "REVIVE_API_IMAGE",
    "REVIVE_WORKER_IMAGE",
    "REVIVE_WEB_IMAGE",
    "API_DIGEST",
    "WORKER_DIGEST",
    "WEB_DIGEST",
    "POSTGRES_DIGEST",
    "REDIS_DIGEST",
    "CADDY_DIGEST",
    "REVIVE_DOMAIN",
    "DOCKER_GID",
    "POSTGRES_PASSWORD",
    "REDIS_PASSWORD",
    "REVIVE_WORKER_TOKEN",
)
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            raise ValueError(f"{path}:{line_number}: expected KEY=VALUE")
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def validate(compose_path: Path, app_path: Path) -> None:
    compose = parse_env(compose_path)
    app = parse_env(app_path)
    missing = [key for key in _COMPOSE_REQUIRED if not compose.get(key)]
    if missing:
        raise ValueError("missing Compose keys: " + ", ".join(missing))
    for key in ("API_DIGEST", "WORKER_DIGEST", "WEB_DIGEST", "POSTGRES_DIGEST", "REDIS_DIGEST", "CADDY_DIGEST"):
        if not _DIGEST.fullmatch(compose[key]):
            raise ValueError(f"{key} must be 64 lowercase hexadecimal characters")
    if compose["REVIVE_WORKER_TOKEN"] != app.get("REVIVE_WORKER__TOKEN"):
        raise ValueError("REVIVE_WORKER_TOKEN must match REVIVE_WORKER__TOKEN")
    app.setdefault("REVIVE_ENV", "prod")
    app.setdefault("POSTGRES_PASSWORD", compose["POSTGRES_PASSWORD"])
    app.setdefault("REDIS_PASSWORD", compose["REDIS_PASSWORD"])
    app.setdefault(
        "DATABASE_URL",
        f"postgresql+asyncpg://revive:{compose['POSTGRES_PASSWORD']}@postgres:5432/revive",
    )
    app.setdefault("REDIS_URL", f"redis://:{compose['REDIS_PASSWORD']}@redis:6379/0")
    ensure_prod(app)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose-env", type=Path, required=True)
    parser.add_argument("--app-env", type=Path, required=True)
    args = parser.parse_args()
    try:
        validate(args.compose_env, args.app_env)
    except (OSError, ValueError, ConfigurationError) as exc:
        parser.error(str(exc))
    print("production environment valid (secret values not displayed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
