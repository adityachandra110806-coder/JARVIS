"""Typed settings read from environment variables. No secrets are hard-coded."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping, Optional


@dataclass(frozen=True)
class Settings:
    pg_dsn: Optional[str] = None
    redis_url: Optional[str] = None
    minio_endpoint: Optional[str] = None
    minio_access_key: Optional[str] = field(default=None, repr=False)
    minio_secret_key: Optional[str] = field(default=None, repr=False)
    minio_secure: bool = False
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Settings":
        e = os.environ if env is None else env

        def get(name: str) -> Optional[str]:
            v = e.get(name)
            return v if v else None

        return cls(
            pg_dsn=get("JARVIS_PG_DSN"),
            redis_url=get("JARVIS_REDIS_URL"),
            minio_endpoint=get("JARVIS_MINIO_ENDPOINT"),
            minio_access_key=get("JARVIS_MINIO_ACCESS_KEY"),
            minio_secret_key=get("JARVIS_MINIO_SECRET_KEY"),
            minio_secure=(e.get("JARVIS_MINIO_SECURE", "").strip().lower() in ("1", "true", "yes")),
            log_level=(get("JARVIS_LOG_LEVEL") or "INFO").upper(),
        )