import io
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

from jarvis_platform.infra import health, metrics, secrets
from jarvis_platform.infra.config import Settings
from jarvis_platform.infra.logging_setup import correlation_scope, setup_logging

REPO = pathlib.Path(__file__).resolve().parents[4]
COMPOSE = REPO / "deploy" / "compose" / "docker-compose.yml"


def test_settings_from_env_and_repr_hides_secrets():
    s = Settings.from_env({"JARVIS_PG_DSN": "dsn", "JARVIS_MINIO_SECRET_KEY": "topsecret",
                           "JARVIS_MINIO_SECURE": "true"})
    assert s.pg_dsn == "dsn" and s.redis_url is None and s.minio_secure
    assert "topsecret" not in repr(s)


def test_json_logging_with_correlation_id():
    buf = io.StringIO()
    log = setup_logging("INFO", stream=buf)
    with correlation_scope("abc"):
        log.info("hello", extra={"k": 1})
    rec = json.loads(buf.getvalue().strip())
    assert rec["correlation_id"] == "abc" and rec["message"] == "hello" and rec["k"] == 1


def test_health_unconfigured_and_down():
    res = health.check_all(Settings())
    assert {r.status for r in res.values()} == {health.UNCONFIGURED}
    r = health._run("x", True, lambda: (_ for _ in ()).throw(ConnectionError("boom")))
    assert r.status == health.DOWN and "boom" not in r.detail
    r = health._run("x", True, lambda: __import__("no_such_mod_xyz"))
    assert r.status == health.UNAVAILABLE


def test_secrets_env_fallback_and_set(monkeypatch):
    class FakeKR:
        store = {}
        @classmethod
        def get_password(cls, s, n): return cls.store.get((s, n))
        @classmethod
        def set_password(cls, s, n, v): cls.store[(s, n)] = v
    monkeypatch.setitem(sys.modules, "keyring", FakeKR)
    monkeypatch.setenv("JARVIS_SECRET_DB_PW", "fromenv")
    assert secrets.get_secret("db-pw") == "fromenv"
    assert secrets.set_secret("db-pw", "fromkr") is True
    assert secrets.get_secret("db-pw") == "fromkr"


def test_secrets_without_keyring(monkeypatch):
    monkeypatch.setitem(sys.modules, "keyring", None)
    assert secrets.set_secret("a", "b") is False
    monkeypatch.setenv("JARVIS_SECRET_A", "e")
    assert secrets.get_secret("a") == "e"


def test_metrics_noop_when_missing(monkeypatch):
    monkeypatch.setattr(metrics, "_prom", None)
    metrics.counter("c_total").labels("x").inc()
    assert metrics.start_metrics_server() is False


def test_compose_text_checks():
    text = COMPOSE.read_text(encoding="utf-8")
    for needle in ("pgvector/pgvector:pg16", "redis:7", "--appendonly", "minio/minio",
                   "prom/prometheus", "grafana/grafana", "healthcheck"):
        assert needle in text
    for line in text.splitlines():
        if line.strip().startswith('- "') and ":" in line and "${" in line and "PORT" in line:
            assert line.strip().startswith('- "127.0.0.1:')
    ex = (COMPOSE.parent / ".env.example").read_text(encoding="utf-8")
    assert "CHANGE_ME" in ex


def test_compose_yaml_parses():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert set(doc["services"]) == {"postgres", "redis", "minio", "prometheus", "grafana"}
    for svc in doc["services"].values():
        for p in svc.get("ports", []):
            assert p.startswith("127.0.0.1:")

# --- audit P1 issues 9, 11, 12, 18 ------------------------------------------
def test_secret_name_is_canonical_across_spellings(monkeypatch):
    """The same secret asked for as ANTHROPIC_API_KEY or anthropic_api_key is ONE entry."""
    class FakeKR:
        store = {}
        @classmethod
        def get_password(cls, s, n): return cls.store.get((s, n))
        @classmethod
        def set_password(cls, s, n, v): cls.store[(s, n)] = v
    monkeypatch.setitem(sys.modules, "keyring", FakeKR)
    monkeypatch.delenv("JARVIS_SECRET_ANTHROPIC_API_KEY", raising=False)
    assert secrets.set_secret("ANTHROPIC_API_KEY", "k1") is True
    assert secrets.get_secret("anthropic_api_key") == "k1"
    assert secrets.get_secret("ANTHROPIC_API_KEY") == "k1"
    assert secrets.get_secret("Anthropic-Api.Key") == "k1"
    assert list(FakeKR.store) == [("jarvis", "anthropic_api_key")]
    assert secrets.set_secret("anthropic_api_key", "k2") is True
    assert secrets.get_secret("ANTHROPIC_API_KEY") == "k2" and len(FakeKR.store) == 1
    # an entry stored under the exact old spelling is still found
    FakeKR.store[("jarvis", "HA_TOKEN")] = "old"
    assert secrets.get_secret("HA_TOKEN") == "old" and secrets.get_secret("ha_token") is None


@pytest.mark.parametrize("bad", ["", "   ", None, 5])
def test_secret_bad_name(bad):
    assert secrets.get_secret(bad) is None and secrets.set_secret(bad, "v") is False


def test_env_example_names_every_app_setting():
    """Every JARVIS_* variable infra.config reads is present in deploy/compose/.env.example."""
    src = (REPO / "01-CORE-ENGINE" / "jarvis_platform" / "infra" / "config.py").read_text(encoding="utf-8")
    wanted = set(re.findall(r'"(JARVIS_[A-Z0-9_]+)"', src))
    assert {"JARVIS_PG_DSN", "JARVIS_REDIS_URL", "JARVIS_MINIO_ENDPOINT", "JARVIS_MINIO_ACCESS_KEY",
            "JARVIS_MINIO_SECRET_KEY"} <= wanted
    env = {}
    for line in (COMPOSE.parent / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    assert wanted <= set(env), sorted(wanted - set(env))
    s = Settings.from_env(env)
    assert s.pg_dsn and s.redis_url and s.minio_endpoint and s.minio_access_key and s.minio_secret_key
    # the example must line up with the container ports/users it sits next to, and hold no real secret
    assert s.pg_dsn.startswith("postgresql://") and "127.0.0.1:5432" in s.pg_dsn
    assert s.redis_url.startswith("redis://:") and "127.0.0.1:6379" in s.redis_url
    assert s.minio_endpoint == "127.0.0.1:9000" and s.minio_access_key == env["MINIO_ROOT_USER"]
    assert s.minio_secret_key == env["MINIO_ROOT_PASSWORD"]
    for v in (s.pg_dsn, s.redis_url, s.minio_access_key, s.minio_secret_key):
        assert "CHANGE_ME" in v


def test_prometheus_can_resolve_host_gateway_on_linux():
    lines = COMPOSE.read_text(encoding="utf-8").splitlines()
    start = lines.index("  prometheus:")
    end = next(i for i in range(start + 1, len(lines)) if re.match(r"^  \S", lines[i]))
    block = "\n".join(lines[start:end])
    assert "extra_hosts:" in block and '"host.docker.internal:host-gateway"' in block


def test_up_scripts_wait_for_health():
    for name in ("up.ps1", "up.sh"):
        text = (COMPOSE.parent / name).read_text(encoding="utf-8")
        assert re.search(r"docker compose --env-file \.env up -d --wait\b", text), name
    assert "$LASTEXITCODE" in (COMPOSE.parent / "up.ps1").read_text(encoding="utf-8")


def _run_ps1(tmp_path, script, fail_on, with_env=True):
    """Run a copy of a compose .ps1 against a fake docker that fails on one subcommand."""
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if sys.platform != "win32" or not exe:
        pytest.skip("needs Windows PowerShell")
    work = tmp_path / "compose"; work.mkdir()
    shutil.copy(COMPOSE.parent / script, work / script)
    if with_env:
        (work / ".env").write_text("X=1\n", encoding="utf-8")
    fake = tmp_path / "bin"; fake.mkdir()
    (fake / "docker.cmd").write_text(
        '@echo off\r\necho %*>>"%~dp0calls.txt"\r\n'
        'echo %* | findstr /C:" %FAKE_DOCKER_FAIL_ON%" >nul\r\n'
        'if not errorlevel 1 exit /b 7\r\nexit /b 0\r\n', encoding="ascii")
    env = dict(os.environ, PATH=str(fake) + os.pathsep + os.environ.get("PATH", ""), FAKE_DOCKER_FAIL_ON=fail_on)
    res = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                          str(work / script)], capture_output=True, text=True, timeout=120, env=env)
    calls = (fake / "calls.txt").read_text(encoding="ascii") if (fake / "calls.txt").exists() else ""
    return res, calls


def test_up_ps1_exits_nonzero_when_compose_up_fails(tmp_path):
    res, calls = _run_ps1(tmp_path, "up.ps1", "up")
    assert res.returncode == 7, (res.stdout, res.stderr)
    assert " up -d --wait" in calls and " ps" in calls  # ps is still shown after a failed up


def test_up_ps1_exits_zero_when_compose_up_succeeds(tmp_path):
    res, calls = _run_ps1(tmp_path, "up.ps1", "never-matches")
    assert res.returncode == 0, (res.stdout, res.stderr)
    assert " up -d --wait" in calls


def test_up_ps1_refuses_without_env_file(tmp_path):
    res, calls = _run_ps1(tmp_path, "up.ps1", "never-matches", with_env=False)
    assert res.returncode != 0 and calls == ""


def test_down_ps1_exits_nonzero_when_compose_down_fails(tmp_path):
    res, _ = _run_ps1(tmp_path, "down.ps1", "down")
    assert res.returncode == 7, (res.stdout, res.stderr)


def test_up_sh_exits_nonzero_when_compose_up_fails(tmp_path):
    if sys.platform == "win32" or not shutil.which("sh"):
        pytest.skip("needs a POSIX sh (not run on Windows)")
    work = tmp_path / "compose"; work.mkdir()
    shutil.copy(COMPOSE.parent / "up.sh", work / "up.sh")
    (work / ".env").write_text("X=1\n", encoding="utf-8")
    fake = tmp_path / "bin"; fake.mkdir()
    d = fake / "docker"
    d.write_text('#!/bin/sh\ncase " $* " in *" up "*) exit 7;; esac\nexit 0\n', encoding="ascii")
    d.chmod(0o755)
    env = dict(os.environ, PATH=str(fake) + os.pathsep + os.environ.get("PATH", ""))
    res = subprocess.run(["sh", str(work / "up.sh")], capture_output=True, text=True, timeout=120, env=env)
    assert res.returncode == 7, (res.stdout, res.stderr)
