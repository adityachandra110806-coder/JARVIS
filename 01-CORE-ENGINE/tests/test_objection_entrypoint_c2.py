"""fix1215 C2: F-002 Track 2B (COUNCIL-fix1215-w1-RULING.md item 14, narrowed).

Pins: one canonical opener (JARVIS_DATA/objections) used for recording
WITHOUT constructing the full Runtime; --verify is read-only for an intact
store (no file created, changed or removed) and returns nonzero for an
absent, fully deleted or partially deleted store, with no creation, replay
or repair; the objection store and sources are protected.
"""

import hashlib
import importlib
import io
import json
import os

import pytest

from core.identity import EntityType, new_id


def entrypoint():
    return importlib.import_module("core.objection_entrypoint")


@pytest.fixture
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_DATA", str(d))
    return d


@pytest.fixture
def no_runtime(monkeypatch):
    """Any attempt to build the full Runtime fails the test."""
    import core.bootstrap as bootstrap

    def refuse(*a, **k):
        raise AssertionError("the full Runtime must not be constructed")
    monkeypatch.setattr(bootstrap, "Runtime", refuse)


def request(mission=None):
    return json.dumps({"mission_id": mission or new_id(EntityType.MISSION),
                       "correlation_id": new_id(EntityType.CORRELATION),
                       "category": "SAFETY_RISK", "evidence": "the step would delete prod"}
                      ).encode("utf-8")


def run(monkeypatch, argv, stdin=b""):
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr("sys.stdin", type("S", (), {"buffer": io.BytesIO(stdin)})())
    code = entrypoint().main(argv)
    return code, json.loads(out.getvalue().strip().splitlines()[-1])


def snapshot(directory):
    result = {}
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        st = os.stat(path)
        with open(path, "rb") as fh:
            result[name] = (st.st_size, st.st_mtime_ns, hashlib.sha256(fh.read()).hexdigest())
    return result


def recorded_store(monkeypatch, data):
    code, out = run(monkeypatch, [], request())
    assert code == 0 and out["sequence"] == 1, out
    return os.path.join(str(data), "objections")


def test_canonical_opener_is_jarvis_data_objections(data):
    ep = entrypoint()
    assert ep.objections_dir_from_env() == os.path.join(str(data), "objections")
    from security.protected_state_registry import OBJECTIONS_SUBDIR
    assert ep.OBJECTIONS_SUBDIR == OBJECTIONS_SUBDIR == "objections"


def test_recording_does_not_construct_the_full_runtime(monkeypatch, data, no_runtime):
    directory = recorded_store(monkeypatch, data)
    assert os.path.isfile(os.path.join(directory, "objections.sqlite3"))


def test_verify_intact_store_is_read_only(monkeypatch, data, no_runtime):
    directory = recorded_store(monkeypatch, data)
    before = snapshot(directory)
    code, out = run(monkeypatch, ["--verify"])
    assert code == 0 and out["state"] == "intact" and out["rows"] == 1
    assert snapshot(directory) == before


def test_verify_absent_store_is_nonzero_and_creates_nothing(monkeypatch, data):
    code, out = run(monkeypatch, ["--verify"])
    assert code != 0 and out["state"] == "absent"
    assert not os.path.exists(os.path.join(str(data), "objections"))


def test_verify_fully_deleted_store_is_nonzero_and_not_recreated(monkeypatch, data):
    directory = recorded_store(monkeypatch, data)
    for name in os.listdir(directory):
        os.remove(os.path.join(directory, name))
    code, out = run(monkeypatch, ["--verify"])
    assert code != 0 and out["state"] == "absent"
    assert os.listdir(directory) == []


@pytest.mark.parametrize("victim", ["objections.sqlite3", "objection_state.sqlite3",
                                    "objections.checkpoint"])
def test_verify_partially_deleted_store_is_nonzero_without_repair(monkeypatch, data, victim):
    directory = recorded_store(monkeypatch, data)
    os.remove(os.path.join(directory, victim))
    before = snapshot(directory)
    code, out = run(monkeypatch, ["--verify"])
    assert code != 0 and out["state"] in ("partial", "broken"), out
    assert snapshot(directory) == before  # no creation, replay or repair
    assert victim not in os.listdir(directory)


def test_objection_store_and_sources_are_protected(tmp_path):
    from security.protected_state_registry import (
        SOURCE_ARTIFACTS, Classification, resolve_runtime_protected_paths)
    from security.scope_guard import FORBIDDEN_RELATIVE
    for rel in ("core/objection.py", "core/objection_entrypoint.py"):
        assert rel in FORBIDDEN_RELATIVE
        assert any(a.relative_path == rel and a.classification is Classification.PROTECTED
                   for a in SOURCE_ARTIFACTS)
    paths = set(resolve_runtime_protected_paths(str(tmp_path)))
    for name in ("objections.sqlite3", "objection_state.sqlite3", "objections.checkpoint",
                 "objections.pending"):
        assert os.path.join(str(tmp_path), "objections", name) in paths
