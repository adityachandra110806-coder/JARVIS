"""Health checks for pg, redis and minio. Missing libs or services degrade to a status."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, Optional

from .config import Settings

OK, DOWN, UNCONFIGURED, UNAVAILABLE = "ok", "down", "unconfigured", "unavailable"


@dataclass(frozen=True)
class HealthResult:
    name: str
    status: str
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status == OK


def _run(name: str, configured: bool, fn: Callable[[], None]) -> HealthResult:
    if not configured:
        return HealthResult(name, UNCONFIGURED)
    try:
        fn()
    except ImportError as exc:
        return HealthResult(name, UNAVAILABLE, f"client library missing: {exc.name}")
    except Exception as exc:  # never raise out of a health check
        return HealthResult(name, DOWN, type(exc).__name__)
    return HealthResult(name, OK)


def check_pg(s: Settings) -> HealthResult:
    def fn() -> None:
        import psycopg
        with psycopg.connect(s.pg_dsn, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    return _run("postgres", bool(s.pg_dsn), fn)


def check_redis(s: Settings) -> HealthResult:
    def fn() -> None:
        import redis
        r = redis.Redis.from_url(s.redis_url, socket_connect_timeout=3)
        if not r.ping():
            raise RuntimeError("no pong")
    return _run("redis", bool(s.redis_url), fn)


def check_minio(s: Settings) -> HealthResult:
    def fn() -> None:
        from minio import Minio
        c = Minio(s.minio_endpoint, access_key=s.minio_access_key,
                  secret_key=s.minio_secret_key, secure=s.minio_secure)
        c.list_buckets()
    return _run("minio", bool(s.minio_endpoint), fn)


def check_all(s: Optional[Settings] = None) -> Dict[str, HealthResult]:
    s = s or Settings.from_env()
    return {r.name: r for r in (check_pg(s), check_redis(s), check_minio(s))}