"""JV-BUG-403 (Council fix1215-w3 item 20): `last_usage` is per thread in the real
ClaudeProvider and OllamaProvider, so each task is charged its own usage when calls interleave.

Hermetic: stubbed API responses. The interleaving is deterministic, not timing-based: thread A's
response object starts thread B's whole metered call (and waits for it) at the exact point
between "A stored its usage" and "A's meter reads it".
"""
import json
import threading
from types import SimpleNamespace

from jarvis_platform.budget import BudgetGuard, default_budget
from jarvis_platform.budget.usage import MeteredProvider, PriceTable
from jarvis_platform.planner.providers import ClaudeProvider, OllamaProvider
import jarvis_platform.planner.providers as P


def _task_of_thread():
    return "TB" if threading.current_thread().name == "TB" else "TA"


def _guard(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("TA", default_budget({}))
    g.start("TB", default_budget({}))
    return g


def _run_b(metered, errors):
    def work():
        try:
            metered.complete("s", "B")
        except BaseException as exc:      # reported by the main thread
            errors.append(exc)
    t = threading.Thread(target=work, name="TB")
    t.start()
    t.join(30)
    assert not t.is_alive()


def test_concurrent_metered_calls_attribute_usage_claude(tmp_path):
    errors, holder = [], {}

    class Interleave:
        """A's response content: iterated by complete() AFTER it stored A's usage."""
        def __iter__(self):
            _run_b(holder["m"], errors)
            return iter([SimpleNamespace(text="from-A")])

    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                who = kw["messages"][0]["content"]
                if who == "A":
                    return SimpleNamespace(content=Interleave(),
                                           usage=SimpleNamespace(input_tokens=100, output_tokens=10))
                return SimpleNamespace(content=[SimpleNamespace(text="from-B")],
                                       usage=SimpleNamespace(input_tokens=7000, output_tokens=7))

    g = _guard(tmp_path)
    p = ClaudeProvider(model="claude-opus-5-5", client=Client())
    m = holder["m"] = MeteredProvider(p, g, _task_of_thread, PriceTable())
    assert m.complete("s", "A") == "from-A"
    assert errors == []
    a, b = g.usage("TA"), g.usage("TB")
    assert (a["calls"], a["tokens"]) == (1, 110)           # A is charged A's usage, not B's
    assert (b["calls"], b["tokens"]) == (1, 7007)
    assert p.last_usage == {"input_tokens": 100, "output_tokens": 10}    # this thread's own call


def test_concurrent_metered_calls_attribute_usage_ollama(tmp_path, monkeypatch):
    errors, holder = [], {}

    class Interleave(dict):
        """A's decoded reply: complete() reads "message" AFTER it stored A's usage."""
        def get(self, key, default=None):
            if key == "message" and not holder.get("done"):
                holder["done"] = True
                _run_b(holder["m"], errors)
            return super().get(key, default)

    class Resp:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(self.body).encode()

    def urlopen(req, timeout=0):
        who = json.loads(req.data.decode())["messages"][1]["content"]
        if who == "A":
            return Resp({"who": "A", "message": {"content": "from-A"},
                         "prompt_eval_count": 100, "eval_count": 10})
        return Resp({"who": "B", "message": {"content": "from-B"},
                     "prompt_eval_count": 7000, "eval_count": 7})

    def loads(text, *a, **kw):
        data = json.loads(text, *a, **kw)
        return Interleave(data) if isinstance(data, dict) and data.get("who") == "A" else data

    monkeypatch.setattr(P.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(P, "json", SimpleNamespace(loads=loads, dumps=json.dumps))
    g = _guard(tmp_path)
    p = OllamaProvider(model="llama3.1", url="http://127.0.0.1:1")
    m = holder["m"] = MeteredProvider(p, g, _task_of_thread, PriceTable())
    assert m.complete("s", "A") == "from-A"
    assert errors == [] and holder["done"] is True
    a, b = g.usage("TA"), g.usage("TB")
    assert (a["calls"], a["tokens"]) == (1, 110)
    assert (b["calls"], b["tokens"]) == (1, 7007)


def test_last_usage_single_thread_contract_is_unchanged_and_other_threads_see_none():
    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                return SimpleNamespace(content=[SimpleNamespace(text="x")],
                                       usage=SimpleNamespace(input_tokens=5, output_tokens=2))

    for p in (ClaudeProvider(client=Client()), OllamaProvider(url="http://127.0.0.1:1")):
        assert p.last_usage is None                         # before any call
        p.last_usage = {"input_tokens": 1, "output_tokens": 1}
        assert p.last_usage == {"input_tokens": 1, "output_tokens": 1}
        seen = []
        t = threading.Thread(target=lambda: seen.append(p.last_usage))
        t.start()
        t.join(10)
        assert seen == [None]                               # another thread never sees it
        p.last_usage = None                                 # the meter's reset still works
        assert p.last_usage is None
    c = ClaudeProvider(client=Client())
    assert c.complete("s", "u") == "x" and c.last_usage == {"input_tokens": 5, "output_tokens": 2}


def test_no_usage_response_still_records_nothing(tmp_path):
    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                return SimpleNamespace(content=[SimpleNamespace(text="x")])

    g = _guard(tmp_path)
    p = ClaudeProvider(client=Client())
    MeteredProvider(p, g, _task_of_thread, PriceTable()).complete("s", "u")
    # no API usage is recorded; COUNCIL-fix1215-w15 item 5 (JV-GOV-406): the sent attempt with
    # unknown usage is charged its reserved bound once (one row, never a reported-usage row)
    u = g.usage("TA")
    assert p.last_usage is None and u["calls"] == 1
    assert u["tokens"] >= p.max_tokens               # the bound (input bound + max_tokens), not 0