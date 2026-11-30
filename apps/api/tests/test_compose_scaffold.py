"""Scaffold contract checks for docker-compose and env example."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_compose_has_postgres_redis_healthchecks():
    compose_path = REPO_ROOT / "docker-compose.yml"
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = data["services"]
    for name in ("postgres", "redis"):
        assert "healthcheck" in services[name], f"{name} missing healthcheck"


def test_compose_api_worker_depend_on_healthy_deps():
    compose_path = REPO_ROOT / "docker-compose.yml"
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = data["services"]
    for name in ("api", "worker"):
        deps = services[name].get("depends_on", {})
        assert "postgres" in deps
        assert "redis" in deps
        assert deps["postgres"].get("condition") == "service_healthy"
        assert deps["redis"].get("condition") == "service_healthy"


def test_api_command_does_not_auto_migrate():
    compose_path = REPO_ROOT / "docker-compose.yml"
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    command = data["services"]["api"].get("command", "")
    if isinstance(command, list):
        command = " ".join(command)
    command_lower = str(command).lower()
    assert "migrate" not in command_lower
    assert "alembic" not in command_lower


def test_env_example_sets_vite_api_base_url():
    env_path = REPO_ROOT / ".env.example"
    content = env_path.read_text(encoding="utf-8")
    assert "VITE_API_BASE_URL=http://localhost:8000" in content