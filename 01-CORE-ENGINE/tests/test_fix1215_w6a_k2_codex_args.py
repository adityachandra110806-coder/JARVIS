"""fix1215 W6a K2 item 30 (JV-SEC-854): model-ID shape and finite timeout
below the F-108 ceiling for CodexCliDispatcher."""

import pytest

from core.codex_cli_dispatcher import CodexCliDispatcher


@pytest.fixture
def dirs(tmp_path):
    work, app = tmp_path / "workspace", tmp_path / "app"
    work.mkdir()
    app.mkdir()
    return {"workdir": str(work), "app_root": str(app)}


@pytest.mark.parametrize("model", ["--dangerous", "-m", "", "a" * 65, "gpt 5", "x/y", "é1",
                                   ".hidden", "ok\n"])
def test_sec854_bad_model_ids_refused(dirs, model):
    with pytest.raises(ValueError, match="model"):
        CodexCliDispatcher(model=model, timeout_seconds=5.0, **dirs)


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), float("-inf"), 86400,
                                     86400.0, 10 ** 400, True])
def test_sec854_bad_timeouts_refused(dirs, timeout):
    with pytest.raises(ValueError, match="timeout_seconds"):
        CodexCliDispatcher(timeout_seconds=timeout, **dirs)


@pytest.mark.parametrize("model", [None, "gpt-6.2-sol", "o3", "a" * 64, "m:1_x.y-z"])
def test_sec854_accepted_model_and_timeout(dirs, model):
    d = CodexCliDispatcher(model=model, timeout_seconds=86399.5, **dirs)
    assert d.model == model and d.timeout_seconds == 86399.5
