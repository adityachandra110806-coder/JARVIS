"""research: multi-source fetch + synthesis. Fetcher and summarizer are injectable."""
from __future__ import annotations

from typing import Callable, Optional

from ._common import ToolError, need

_fetcher: Optional[Callable] = None
_summarizer: Optional[Callable] = None


def configure(fetcher: Optional[Callable] = None, summarizer: Optional[Callable] = None) -> None:
    global _fetcher, _summarizer
    _fetcher, _summarizer = fetcher, summarizer


def _default_fetch(url: str) -> dict:
    from capabilities.research import fetch_and_extract  # SSRF-guarded
    r = fetch_and_extract(url)
    return {"url": r.url, "status": r.status, "title": r.title, "text": r.text_excerpt}


def _default_summarize(question: str, sources: list) -> str:
    return "\n".join(f"- [{s['title'] or s['url']}] {s['text'][:300]}" for s in sources)


def run(params: dict) -> dict:
    question = need(params, "question")
    urls = need(params, "urls", list)
    if not urls or len(urls) > 10 or not all(isinstance(u, str) for u in urls):
        raise ToolError("urls: 1-10 strings")
    fetch = _fetcher or _default_fetch
    sources, errors = [], []
    for u in urls:
        try:
            sources.append(dict(fetch(u)))
        except Exception as exc:  # one bad source must not sink the rest
            errors.append({"url": u, "error": f"{type(exc).__name__}: {exc}"})
    if not sources:
        return {"ok": False, "summary": "", "sources": [], "errors": errors}
    summary = (_summarizer or _default_summarize)(question, sources)
    return {"ok": True, "summary": summary, "sources": [s.get("url") for s in sources],
            "errors": errors}


TOOLS = [{"action": "research_synthesize", "tier": 1, "scopes": ["net.fetch"], "run": run,
          "description": "Fetch several URLs and synthesize an answer with citations."}]
