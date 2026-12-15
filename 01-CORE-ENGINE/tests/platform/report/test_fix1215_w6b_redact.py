"""fix1215 W6b item 42 (COUNCIL-fix1215-w6b-RULING), JV-SEC-954: URI credentials with an EMPTY user
name are redacted, and names ending in _URL / _DSN are secret names."""
import pytest

from jarvis_platform.evidence import redact as R

PW = "s3cretPw-99x"


@pytest.mark.parametrize("text", [
    f"redis://:{PW}@cache.example:6379/0",                      # empty user (was not redacted)
    f"connecting to amqp://:{PW}@mq.example/vhost failed",
    f"postgres://app:{PW}@db.example/prod",                     # populated user (already redacted)
    f"https://deploy:{PW}@git.example.com/x.git",
])
def test_uri_credentials_are_redacted_with_empty_and_populated_user(text):
    out = R.redact_patterns(text)
    assert PW not in out and R.REDACTED in out
    assert out.split("://")[0] == text.split("://")[0]          # the scheme stays readable


def test_empty_user_uri_keeps_host_and_path_readable():
    assert R.redact_patterns(f"redis://:{PW}@cache.example:6379/0") == \
        f"redis://:{R.REDACTED}@cache.example:6379/0"


@pytest.mark.parametrize("text", [
    "DATABASE_URL=postgres://db.internal/prod-tenant-7781",
    "export REDIS_URL=redis://cache.internal:6379/4",
    "SENTRY_DSN=https://o1234.ingest.example/5550001",
    "sentry-dsn: https://o1234.ingest.example/5550001",
    '"BROKER_URL": "amqp://mq.internal/orders-vhost"',
])
def test_named_url_and_dsn_values_are_redacted(text):
    out = R.redact_patterns(text)
    assert R.REDACTED in out
    for tail in ("prod-tenant-7781", "6379/4", "5550001", "orders-vhost"):
        assert tail not in out
    assert out.split(R.REDACTED)[0].rstrip("\"' =:").lower().endswith(("url", "dsn"))   # name kept


def test_url_and_dsn_environment_values_are_redacted_as_literals(monkeypatch):
    monkeypatch.setenv("JARVIS_TEST_BACKEND_URL", "https://backend.internal/tenant-4242")
    monkeypatch.setenv("JARVIS_TEST_DSN", "dsn-literal-value-777")
    out = R.redact("called https://backend.internal/tenant-4242 with dsn-literal-value-777")
    assert "tenant-4242" not in out and "dsn-literal-value-777" not in out


@pytest.mark.parametrize("plain", [
    "http://host/path",
    "see https://example.com/docs/page?id=3 for details",
    "GET http://127.0.0.1:8080/api/state returned 200",
    "the url was not reachable",
    "curl: (6) could not resolve host: example.com",
])
def test_an_ordinary_credential_free_url_is_preserved(plain):
    assert R.redact_patterns(plain) == plain
