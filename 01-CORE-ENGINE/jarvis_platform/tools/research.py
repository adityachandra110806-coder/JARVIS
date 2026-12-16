"""research: multi-source fetch + synthesis. Fetcher and summarizer are injectable.

JV-SEC-501 (Council fix1215 W3 item 22): every fetch destination must be on the operator's host
allowlist, the root-set environment variable ``JARVIS_RESEARCH_HOSTS`` (comma or whitespace
separated host names). The match is on the exact normalized host (lowercase, no trailing dot,
IDNA): no wildcards, no suffix match. An unset, empty or malformed list refuses every fetch
(fail closed). A URL longer than ``MAX_URL_CHARS`` is refused. Both checks run before any
connection to the initial URL and, through ``capabilities.research``'s redirect handler, before
any connection to a redirect target; the existing SSRF checks stay in force after them. There is
no step- or model-controlled way to set or widen the list. The destination host names are
returned in the step result (``destinations``, and ``host`` on each error), which is what the
evidence store keeps; a refusal names the host in the error text that reaches the audit row.
"""
from __future__ import annotations

import os
import re
import urllib.parse
from typing import Callable, FrozenSet, Optional

from ._common import ToolError, need

HOSTS_ENV = "JARVIS_RESEARCH_HOSTS"
MAX_URL_CHARS = 2048
_HOST_LABELS = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")

_fetcher: Optional[Callable] = None
_summarizer: Optional[Callable] = None


def configure(fetcher: Optional[Callable] = None, summarizer: Optional[Callable] = None) -> None:
    global _fetcher, _summarizer
    _fetcher, _summarizer = fetcher, summarizer


def _normalize_host(host: object) -> Optional[str]:
    """Lowercase ASCII (IDNA) host with no trailing dot, or None when it is not a plain host
    name / IPv4 literal / IPv6 literal."""
    if not isinstance(host, str):
        return None
    h = host.strip().lower()
    if h.endswith("."):
        h = h[:-1]
    if not h or len(h) > 253:
        return None
    if ":" in h:                                   # IPv6 literal (urlsplit strips the brackets)
        import ipaddress
        try:
            return ipaddress.IPv6Address(h).compressed
        except ValueError:
            return None
    try:
        h = h.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    return h if _HOST_LABELS.match(h) else None


def allowed_hosts() -> FrozenSet[str]:
    """The operator allowlist from JARVIS_RESEARCH_HOSTS. Unset/empty = empty set. ANY entry that
    is not a plain host (a scheme, port, path, wildcard, userinfo) makes the whole list invalid:
    the empty set is returned, so every fetch is refused (fail closed, never a partial list)."""
    raw = os.environ.get(HOSTS_ENV)
    if not isinstance(raw, str):
        return frozenset()
    hosts = set()
    for entry in re.split(r"[,\s]+", raw.strip()):
        if not entry:
            continue
        if entry.startswith("[") and entry.endswith("]"):
            entry = entry[1:-1]
        h = _normalize_host(entry)
        if h is None:
            return frozenset()
        hosts.add(h)
    return frozenset(hosts)


def destination_host(url: object) -> str:
    """The normalized allowlisted host of `url`, or ToolError (refusal). Checks, in order: type,
    length cap, http(s) scheme, parseable host, no userinfo, non-empty allowlist, exact match."""
    if not isinstance(url, str) or not url.strip():
        raise ToolError("research: url must be a non-empty string: refused")
    if len(url) > MAX_URL_CHARS:
        raise ToolError(f"research: url longer than {MAX_URL_CHARS} characters "
                        f"({len(url)}): refused")
    try:
        parts = urllib.parse.urlsplit(url)
        raw_host, _port = parts.hostname, parts.port
    except ValueError:
        raise ToolError("research: url cannot be parsed: refused") from None
    if parts.scheme not in ("http", "https"):
        raise ToolError("research: only http(s) urls are fetched: refused")
    if parts.username is not None or parts.password is not None:
        raise ToolError("research: url with userinfo: refused")
    host = _normalize_host(raw_host)
    if host is None:
        raise ToolError("research: url has no valid host: refused")
    allowed = allowed_hosts()
    if not allowed:
        raise ToolError(f"research: no fetch hosts are allowlisted ({HOSTS_ENV} is unset, empty "
                        f"or invalid): fetch to host {host!r} refused")
    if host not in allowed:
        raise ToolError(f"research: host {host!r} is not in {HOSTS_ENV}: refused")
    return host


def _check_redirect_or_initial(url: str) -> None:
    """destination_check for capabilities.research.fetch_and_extract (initial URL and every
    redirect hop, before DNS and connect): the same refusal, as that module's error type."""
    try:
        destination_host(url)
    except ToolError as exc:
        from capabilities.research import ResearchError
        raise ResearchError(str(exc)) from None


def _default_fetch(url: str) -> dict:
    from capabilities.research import fetch_and_extract  # SSRF-guarded
    r = fetch_and_extract(url, destination_check=_check_redirect_or_initial)
    return {"url": r.url, "status": r.status, "title": r.title, "text": r.text_excerpt}


def _default_summarize(question: str, sources: list) -> str:
    return "\n".join(f"- [{s['title'] or s['url']}] {s['text'][:300]}" for s in sources)


def run(params: dict) -> dict:
    question = need(params, "question")
    urls = need(params, "urls", list)
    if not urls or len(urls) > 10 or not all(isinstance(u, str) for u in urls):
        raise ToolError("urls: 1-10 strings")
    # JV-SEC-501: every URL is checked BEFORE the first fetch; one refused URL refuses the step
    # (nothing is fetched), whatever fetcher is wired in.
    hosts = [destination_host(u) for u in urls]
    fetch = _fetcher or _default_fetch
    sources, errors, reached = [], [], []
    for u, host in zip(urls, hosts):
        try:
            src = dict(fetch(u))
            # a fetcher that followed a redirect reports the final URL: it must be allowlisted too
            final = src.get("url")
            if isinstance(final, str) and final != u:
                host = destination_host(final)
            sources.append(src)
            if host not in reached:
                reached.append(host)
        except Exception as exc:  # one bad source must not sink the rest
            errors.append({"url": u, "host": host, "error": f"{type(exc).__name__}: {exc}"})
    requested = sorted(set(hosts))
    if not sources:
        return {"ok": False, "summary": "", "sources": [], "errors": errors,
                "destinations": requested,
                "error": "no source could be fetched (hosts: " + ", ".join(requested) + ")"}
    summary = (_summarizer or _default_summarize)(question, sources)
    return {"ok": True, "summary": summary, "sources": [s.get("url") for s in sources],
            "errors": errors, "destinations": requested, "fetched_hosts": reached}


TOOLS = [{"action": "research_synthesize", "tier": 1, "scopes": ["net.fetch"], "run": run,
          "description": "Fetch several URLs (allowlisted hosts only) and synthesize an answer "
                         "with citations."}]
