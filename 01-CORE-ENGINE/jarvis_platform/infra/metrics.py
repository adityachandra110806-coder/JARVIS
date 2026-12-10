"""Prometheus metrics; every helper is a no-op when prometheus_client is missing."""
from __future__ import annotations

try:
    import prometheus_client as _prom
except ImportError:  # pragma: no cover - exercised via monkeypatch
    _prom = None

AVAILABLE = _prom is not None


class _Noop:
    def labels(self, *a, **k):
        return self

    def inc(self, *a, **k):
        pass

    def set(self, *a, **k):
        pass

    def observe(self, *a, **k):
        pass


_cache: dict = {}


def _make(kind: str, name: str, doc: str, labels):
    if _prom is None:
        return _Noop()
    key = (kind, name)
    if key not in _cache:
        _cache[key] = getattr(_prom, kind)(name, doc, list(labels))
    return _cache[key]


def counter(name: str, doc: str = "", labels=()):
    return _make("Counter", name, doc or name, labels)


def gauge(name: str, doc: str = "", labels=()):
    return _make("Gauge", name, doc or name, labels)


def histogram(name: str, doc: str = "", labels=()):
    return _make("Histogram", name, doc or name, labels)


def start_metrics_server(port: int = 9108, addr: str = "127.0.0.1") -> bool:
    if _prom is None:
        return False
    _prom.start_http_server(port, addr=addr)
    return True