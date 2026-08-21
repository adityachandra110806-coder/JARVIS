import os
import hashlib
from dataclasses import FrozenInstanceError

import pytest

from capabilities.documents import generate_pdf, validate_pdf
from capabilities.local_dispatcher import LocalDispatchError, LocalDispatcher


@pytest.fixture
def dispatcher(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    workdir = tmp_path / "app" / "workspace"
    workdir.mkdir()
    return LocalDispatcher(
        workdir=str(workdir),
        app_root=str(app),
        db_path=str(tmp_path / "product_memory.db"),
        memory_namespace="mission-a",
        timeout_seconds=10.0,
    )


def test_rejects_workdir_equal_to_app_root(tmp_path):
    with pytest.raises(ValueError):
        LocalDispatcher(
            workdir=str(tmp_path),
            app_root=str(tmp_path),
            db_path=str(tmp_path / "product_memory.db"),
            memory_namespace="mission-a",
        )


def test_rejects_workdir_containing_app_root(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    with pytest.raises(ValueError):
        LocalDispatcher(
            workdir=str(tmp_path),
            app_root=str(app),
            db_path=str(tmp_path / "product_memory.db"),
            memory_namespace="mission-a",
        )


def test_run_python_success(dispatcher):
    result = dispatcher({"action": "run_python", "args": {"code": "print('hi')"}})
    assert result["returncode"] == 0
    assert "hi" in result["stdout"]


def test_run_python_failure_raises_with_traceback_excerpt(dispatcher):
    with pytest.raises(LocalDispatchError) as exc:
        dispatcher({"action": "run_python", "args": {"code": "print(1/0)"}})
    assert "ZeroDivisionError" in str(exc.value)


def test_write_then_read_roundtrip(dispatcher):
    dispatcher(
        {"action": "write_file", "args": {"path": "x.txt", "content": "hello"}}
    )
    result = dispatcher({"action": "read_file", "args": {"path": "x.txt"}})
    assert result["content"] == "hello"


def test_path_escape_is_refused(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": "../../outside.txt"}})


def test_absolute_path_outside_workdir_is_refused(dispatcher, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": str(outside)}})


def test_unsupported_action_refused(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "run_shell", "args": {}})


def test_list_dir(dispatcher):
    dispatcher({"action": "write_file", "args": {"path": "a.txt", "content": ""}})
    result = dispatcher({"action": "list_dir", "args": {"path": "."}})
    assert "a.txt" in result["entries"]


def test_memory_write_read_persists_within_bound_namespace(dispatcher):
    assert dispatcher(
        {
            "action": "memory_write",
            "args": {"namespace": "mission-a", "key": "preference", "value": "tea"},
        }
    ) == {"written": True}
    assert dispatcher(
        {
            "action": "memory_read",
            "args": {"namespace": "mission-a", "key": "preference"},
        }
    ) == {"value": "tea"}
    assert dispatcher(
        {
            "action": "memory_read",
            "args": {"namespace": "mission-a", "key": "missing"},
        }
    ) == {"value": None}


@pytest.mark.parametrize("action", ["memory_read", "memory_write"])
def test_memory_step_cannot_override_construction_bound_namespace(dispatcher, action):
    args = {"namespace": "mission-b", "key": "preference"}
    if action == "memory_write":
        args["value"] = "coffee"

    with pytest.raises(LocalDispatchError, match="construction-bound scope"):
        dispatcher({"action": action, "args": args})


def test_memory_namespace_is_immutable_after_construction(dispatcher):
    with pytest.raises(FrozenInstanceError):
        dispatcher.memory_namespace = "mission-b"


def test_memory_db_path_cannot_equal_governance_db(tmp_path, monkeypatch):
    app = tmp_path / "app"
    workdir = app / "workspace"
    workdir.mkdir(parents=True)
    governance_db = tmp_path / "jarvis_audit.db"
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(governance_db))

    with pytest.raises(ValueError, match="separate from H0 governance"):
        LocalDispatcher(
            workdir=str(workdir),
            app_root=str(app),
            db_path=str(governance_db),
            memory_namespace="mission-a",
        )


@pytest.mark.parametrize(
    "action,args",
    [
        ("memory_write", None),
        ("memory_write", []),
        ("memory_write", {"key": "k", "value": "v"}),
        ("memory_write", {"namespace": "", "key": "k", "value": "v"}),
        ("memory_write", {"namespace": 1, "key": "k", "value": "v"}),
        ("memory_write", {"namespace": "n" * 129, "key": "k", "value": "v"}),
        ("memory_write", {"namespace": "n", "key": "", "value": "v"}),
        ("memory_write", {"namespace": "n", "key": "k" * 513, "value": "v"}),
        ("memory_write", {"namespace": "n", "key": "k"}),
        ("memory_write", {"namespace": "n", "key": "k", "value": 1}),
        ("memory_write", {"namespace": "n", "key": "k", "value": "v" * 65_537}),
        ("memory_read", {"namespace": "n"}),
    ],
)
def test_memory_actions_reject_malformed_or_oversized_input(dispatcher, action, args):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": action, "args": args})


def test_generate_document_returns_only_validated_metadata(dispatcher):
    title = "Integration Evidence"
    lines = ["memory persisted", "governance traversed"]
    expected_pdf = generate_pdf(title, lines)
    object_count, page_count = validate_pdf(expected_pdf)

    result = dispatcher(
        {"action": "generate_document", "args": {"title": title, "lines": lines}}
    )

    assert result == {
        "byte_count": len(expected_pdf),
        "object_count": object_count,
        "page_count": page_count,
        "content_sha256": hashlib.sha256(expected_pdf).hexdigest(),
    }
    assert set(result) == {
        "byte_count",
        "object_count",
        "page_count",
        "content_sha256",
    }
    assert all(not isinstance(value, bytes) for value in result.values())


@pytest.mark.parametrize(
    "args",
    [
        None,
        [],
        {"lines": []},
        {"title": "", "lines": []},
        {"title": 1, "lines": []},
        {"title": "t" * 257, "lines": []},
        {"title": "t"},
        {"title": "t", "lines": ()},
        {"title": "t", "lines": [1]},
        {"title": "t", "lines": ["line"] * 41},
        {"title": "t", "lines": ["x" * 1_001]},
        {"title": "t", "lines": ["x" * 801] * 40},
    ],
)
def test_generate_document_rejects_malformed_or_oversized_input(dispatcher, args):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "generate_document", "args": args})
