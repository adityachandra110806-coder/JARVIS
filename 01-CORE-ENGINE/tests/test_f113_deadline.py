"""F-113 deadline and resolver-cap behavior without live DNS or sleeps."""

import socket
import threading
import urllib.request

import pytest

from capabilities import research


def _answer(host, port, *, blocked=False):
    ip = "127.0.0.1" if blocked else "8.8.8.8"
    return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))]


def test_initial_dns_timeout_discards_late_answer_and_recovers(monkeypatch):
    release = threading.Event()
    started = threading.Event()
    clock = [0.0]
    baseline = research.resolver_worker_counts()

    def resolver(host, port, *, type):
        started.set()
        assert release.wait(5)
        return _answer(host, port)

    def expire(done, remaining):
        assert started.wait(5)
        clock[0] = 2.0
        return False

    monkeypatch.setattr(research.socket, "getaddrinfo", resolver)
    monkeypatch.setattr(research, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(research, "_wait_for_resolution", expire)
    monkeypatch.setattr(research.urllib.request, "build_opener",
                        lambda *args: pytest.fail("late DNS answer reached opener"))
    try:
        with pytest.raises(research.ResearchError, match="DNS resolution exceeded"):
            research.fetch_and_extract("http://example.test/", timeout=1)
        counts = research.resolver_worker_counts()
        assert counts["live"] == baseline["live"] + 1
        assert counts["abandoned_live"] == baseline["abandoned_live"] + 1
    finally:
        release.set()
    # Join before checking that exited workers have been reaped.
    for thread in threading.enumerate():
        if thread.name == "research-resolver":
            thread.join(5)
    assert research.resolver_worker_counts()["live"] == baseline["live"]
    assert research.resolver_worker_counts()["abandoned_live"] == baseline["abandoned_live"]


def test_resolver_cap_refuses_without_an_extra_worker(monkeypatch):
    release = threading.Event()
    clock = [0.0]
    baseline = research.resolver_worker_counts()
    calls = [0]

    def resolver(host, port, *, type):
        calls[0] += 1
        assert release.wait(5)
        return _answer(host, port)

    monkeypatch.setattr(research.socket, "getaddrinfo", resolver)
    monkeypatch.setattr(research, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(research, "_wait_for_resolution", lambda done, remaining: False)
    try:
        for _ in range(research._RESOLVER_WORKER_CAP):
            clock[0] = 0.0
            with pytest.raises(research.ResearchError, match="DNS resolution exceeded"):
                research.fetch_and_extract("http://example.test/", timeout=1)
        assert research.resolver_worker_counts()["live"] == research._RESOLVER_WORKER_CAP
        clock[0] = 0.0
        with pytest.raises(research.ResearchError, match="capacity exhausted"):
            research.fetch_and_extract("http://example.test/", timeout=1)
        assert research.resolver_worker_counts()["live"] == research._RESOLVER_WORKER_CAP
        assert research.resolver_worker_counts()["cap_refusals"] == baseline["cap_refusals"] + 1
    finally:
        release.set()
    for thread in threading.enumerate():
        if thread.name == "research-resolver":
            thread.join(5)
    assert research.resolver_worker_counts()["live"] == baseline["live"]
    assert research.resolver_worker_counts()["abandoned_live"] == baseline["abandoned_live"]
    assert calls[0] == research._RESOLVER_WORKER_CAP


def test_admission_lock_wait_expires_without_starting_resolver(monkeypatch):
    attempted = threading.Event()
    expire_wait = threading.Event()
    errors = []
    resolver_calls = []
    baseline = research.resolver_worker_counts()
    lock = research._resolver_lock
    observed_timeouts = []
    clock = [0.0]

    class ProbedLock:
        def acquire(self, *args, **kwargs):
            if threading.current_thread().name == "admission-caller":
                observed_timeouts.append(kwargs.get("timeout"))
                attempted.set()  # The caller reached acquisition with the lock held.
                if observed_timeouts[-1] is not None:
                    assert expire_wait.wait(5)
                    clock[0] = 2.0
                    return False  # Inject expiry of the bounded acquisition.
            return lock.acquire(*args, **kwargs)

        def release(self):
            lock.release()

        def __enter__(self):
            self.acquire()
            return self

        def __exit__(self, *args):
            self.release()

    def resolver(*args, **kwargs):
        resolver_calls.append((args, kwargs))
        return _answer(args[0], args[1])

    def caller():
        try:
            research.fetch_and_extract("http://example.test/", timeout=1)
        except BaseException as exc:
            errors.append(exc)

    monkeypatch.setattr(research, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(research, "_resolver_lock", ProbedLock())
    monkeypatch.setattr(research.socket, "getaddrinfo", resolver)
    lock.acquire()
    thread = threading.Thread(target=caller, name="admission-caller")
    try:
        thread.start()
        assert attempted.wait(5)
        expire_wait.set()
        thread.join(5)  # The real lock remains held through injected expiry.
        assert not thread.is_alive(), "admission waited past its deadline"
    finally:
        expire_wait.set()
        lock.release()
        thread.join(5)
    assert len(observed_timeouts) == 1 and observed_timeouts[0] > 0
    assert len(errors) == 1 and isinstance(errors[0], research.ResearchError)
    assert not resolver_calls
    assert research.resolver_worker_counts() == baseline


def test_post_start_lock_wait_expires_with_worker_counted(monkeypatch):
    baseline = research.resolver_worker_counts()
    lock = research._resolver_lock
    started = threading.Event()
    proceed = threading.Event()
    attempted = threading.Event()
    release_resolver = threading.Event()
    errors = []
    clock = [0.0]
    timeouts = []
    original_start = threading.Thread.start

    class ProbedLock:
        def acquire(self, *args, **kwargs):
            if threading.current_thread().name == "poststart-caller":
                timeouts.append(kwargs.get("timeout"))
                if len(timeouts) == 2:
                    attempted.set()  # The caller is at the post-start acquisition.
                    if timeouts[-1] is not None:
                        clock[0] = 2.0
                        return False  # Inject an expired bounded wait.
            return lock.acquire(*args, **kwargs)

        def release(self):
            lock.release()

        def __enter__(self):
            self.acquire()
            return self

        def __exit__(self, *args):
            self.release()

    def gated_start(self):
        original_start(self)
        if self.name == "research-resolver":
            started.set()
            assert proceed.wait(5)

    def resolver(host, port, *, type):
        assert release_resolver.wait(5)
        return _answer(host, port)

    def caller():
        try:
            research.fetch_and_extract("http://example.test/", timeout=1)
        except BaseException as exc:
            errors.append(exc)

    monkeypatch.setattr(research, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(research, "_resolver_lock", ProbedLock())
    monkeypatch.setattr(research.threading.Thread, "start", gated_start)
    monkeypatch.setattr(research.socket, "getaddrinfo", resolver)
    thread = threading.Thread(target=caller, name="poststart-caller")
    try:
        thread.start()
        assert started.wait(5)
        lock.acquire()
        try:
            proceed.set()
            assert attempted.wait(5)
            thread.join(1)
            assert not thread.is_alive(), "post-start lock wait passed the deadline"
        finally:
            lock.release()
        assert timeouts[1] is not None and timeouts[1] > 0
        assert len(errors) == 1 and isinstance(errors[0], research.ResearchError)
        counts = research.resolver_worker_counts()
        assert counts["live"] == baseline["live"] + 1
        assert counts["abandoned_live"] == baseline["abandoned_live"] + 1
    finally:
        proceed.set()
        release_resolver.set()
        thread.join(5)
        for worker in threading.enumerate():
            if worker.name == "research-resolver":
                worker.join(5)
    assert research.resolver_worker_counts() == baseline


def test_resolver_start_failure_is_research_error_and_recovers_slot(monkeypatch):
    baseline = research.resolver_worker_counts()
    original_start = threading.Thread.start
    calls = []

    def failed_start(self):
        if self.name == "research-resolver":
            raise RuntimeError("injected start failure")
        return original_start(self)

    def resolver(host, port, *, type):
        calls.append(host)
        return _answer(host, port)

    monkeypatch.setattr(research.threading.Thread, "start", failed_start)
    monkeypatch.setattr(research.socket, "getaddrinfo", resolver)
    with pytest.raises(research.ResearchError, match="failed to start"):
        research.fetch_and_extract("http://example.test/", timeout=1)
    assert research.resolver_worker_counts() == baseline
    assert not calls

    monkeypatch.setattr(research.threading.Thread, "start", original_start)
    budget = research._FetchBudget(research._monotonic() + 1)
    assert research._bounded_getaddrinfo("example.test", 80, budget) == _answer("example.test", 80)
    for worker in threading.enumerate():
        if worker.name == "research-resolver":
            worker.join(5)
    assert calls == ["example.test"]
    assert research.resolver_worker_counts() == baseline


def test_redirect_dns_uses_remaining_deadline(monkeypatch):
    clock = [0.0]
    release = threading.Event()
    started = threading.Event()
    monkeypatch.setattr(research, "_monotonic", lambda: clock[0])

    def resolver(host, port, *, type):
        started.set()
        assert release.wait(5)
        return _answer(host, port)

    def expire(done, remaining):
        assert remaining == pytest.approx(0.25)
        assert started.wait(5)
        clock[0] = 1.0
        return False

    monkeypatch.setattr(research.socket, "getaddrinfo", resolver)
    monkeypatch.setattr(research, "_wait_for_resolution", expire)
    budget = research._FetchBudget(1.0)
    req = urllib.request.Request("http://example.test/")
    req._fetch_budget = budget
    clock[0] = 0.75
    try:
        with pytest.raises(research.ResearchError, match="DNS resolution exceeded"):
            research._SSRFSafeRedirectHandler(False).redirect_request(
                req, None, 302, "Found", {}, "http://redirect.test/")
    finally:
        release.set()
    for thread in threading.enumerate():
        if thread.name == "research-resolver":
            thread.join(5)


def test_deadline_starts_before_validation_and_setup(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(research, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(research.socket, "getaddrinfo",
                        lambda host, port, *, type: _answer(host, port))
    original = research.urllib.request.build_opener

    def delayed_opener(*args):
        clock[0] = 2.0
        return original(*args)

    monkeypatch.setattr(research.urllib.request, "build_opener", delayed_opener)
    with pytest.raises(research.ResearchError, match="total timeout"):
        research.fetch_and_extract("http://example.test/", timeout=1)


def test_expiry_during_validation_never_starts_dns(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(research, "_monotonic", lambda: clock[0])
    original = research._request_destination

    def delayed_destination(url):
        destination = original(url)
        clock[0] = 2.0
        return destination

    monkeypatch.setattr(research, "_request_destination", delayed_destination)
    monkeypatch.setattr(research.socket, "getaddrinfo",
                        lambda *args, **kwargs: pytest.fail("DNS started after expiry"))
    with pytest.raises(research.ResearchError, match="total timeout"):
        research.fetch_and_extract("http://example.test/", timeout=1)


def test_expiry_during_html_extraction_cannot_return(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(research, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(research.socket, "getaddrinfo",
                        lambda host, port, *, type: _answer(host, port))

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read1(self, size):
            return b""

    class Opener:
        def open(self, req, *, timeout):
            assert timeout <= 1
            return Response()

    monkeypatch.setattr(research.urllib.request, "build_opener", lambda *args: Opener())
    original_feed = research._TextExtractor.feed

    def delayed_feed(self, html):
        original_feed(self, html)
        clock[0] = 2.0

    monkeypatch.setattr(research._TextExtractor, "feed", delayed_feed)
    with pytest.raises(research.ResearchError, match="total timeout"):
        research.fetch_and_extract("http://example.test/", timeout=1)


def test_full_answer_set_still_rejects_blocked_and_pins_numeric(monkeypatch):
    monkeypatch.setattr(research.socket, "getaddrinfo",
                        lambda host, port, *, type: _answer(host, port) + _answer(host, port, blocked=True))
    with pytest.raises(research.ResearchError, match="SSRF protection"):
        research._check_url_is_not_ssrf_target("http://example.test/", False)
    monkeypatch.setattr(research.socket, "getaddrinfo",
                        lambda host, port, *, type: _answer(host, port))
    pin = research._check_url_is_not_ssrf_target("http://example.test/", False)
    assert pin.sockaddr == ("8.8.8.8", 80)
