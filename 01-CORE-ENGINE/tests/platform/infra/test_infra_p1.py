import io
import json
import logging
import pathlib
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