from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("validate_prod_env", ROOT / "tools" / "validate_prod_env.py")
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
validate = _MODULE.validate


def test_production_env_validator_accepts_complete_inputs(tmp_path: Path) -> None:
    compose = {
        "REVIVE_API_IMAGE": "ghcr.io/acme/reviveos-api",
        "REVIVE_WORKER_IMAGE": "ghcr.io/acme/reviveos-worker",
        "REVIVE_WEB_IMAGE": "ghcr.io/acme/reviveos-web",
        "API_DIGEST": "a" * 64,
        "WORKER_DIGEST": "b" * 64,
        "WEB_DIGEST": "c" * 64,
        "POSTGRES_DIGEST": "d" * 64,
        "REDIS_DIGEST": "e" * 64,
        "CADDY_DIGEST": "f" * 64,
        "REVIVE_DOMAIN": "revive.example.com",
        "DOCKER_GID": "999",
        "POSTGRES_PASSWORD": "1" * 64,
        "REDIS_PASSWORD": "2" * 64,
        "REVIVE_WORKER_TOKEN": "worker-token-" + "x" * 48,
    }
    app = {
        "REVIVE_ENV": "prod",
        "S3_ENDPOINT": "https://s3.example.com",
        "S3_ACCESS_KEY": "access",
        "S3_SECRET_KEY": "s" * 40,
        "S3_BUCKET": "revive",
        "REVIVE_JWT__SECRET": "j" * 40,
        "REVIVE_WORKER__TOKEN": compose["REVIVE_WORKER_TOKEN"],
        "POSTGRES_PASSWORD": compose["POSTGRES_PASSWORD"],
        "REDIS_PASSWORD": compose["REDIS_PASSWORD"],
        "DATABASE_URL": "postgresql+asyncpg://revive:db@postgres/revive",
        "REDIS_URL": "redis://:redis@redis:6379/0",
    }
    compose_file, app_file = tmp_path / "compose.env", tmp_path / "app.env"
    compose_file.write_text("\n".join(f"{key}={value}" for key, value in compose.items()), encoding="utf-8")
    app_file.write_text("\n".join(f"{key}={value}" for key, value in app.items()), encoding="utf-8")
    validate(compose_file, app_file)


def test_production_env_validator_rejects_templates_without_echoing_values(tmp_path: Path) -> None:
    compose_file = ROOT / "infra/envs/compose.env.template"
    app_file = ROOT / "infra/envs/revive.prod.env.template"
    with pytest.raises(ValueError):
        validate(compose_file, app_file)
