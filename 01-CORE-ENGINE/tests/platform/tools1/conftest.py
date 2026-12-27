import pytest


@pytest.fixture(autouse=True)
def _workspace_root(tmp_path):
    # Owner decision 2026-12-09: file/app tools are confined to ONE configured workspace root.
    # Pin it to the test's tmp dir; step-supplied `workspace` values may only narrow inside it.
    from jarvis_platform.tools import _common, security
    _common.configure_workspace_root(str(tmp_path))
    yield
    _common.configure_workspace_root(None)
    security.configure(None)
