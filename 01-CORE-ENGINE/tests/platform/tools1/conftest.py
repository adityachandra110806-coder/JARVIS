import pytest

# JV-SEC-1254 / JV-SEC-1300 (COUNCIL-fix1215-w2 item 9): a synthetic variable seeded into the
# PARENT (test) process. The contained-child fixtures build the child's environment the way
# production does, so this must never reach a child.
PARENT_SEED = "JARVIS_W2_PARENT_SEED"
PARENT_SEED_VALUE = "parent-secret-must-not-reach-the-child"


@pytest.fixture(autouse=True)
def _workspace_root(tmp_path):
    # Owner decision 2026-12-09: file/app tools are confined to ONE configured workspace root.
    # Pin it to the test's tmp dir; step-supplied `workspace` values may only narrow inside it.
    from jarvis_platform.tools import _common, security
    _common.configure_workspace_root(str(tmp_path))
    yield
    _common.configure_workspace_root(None)
    security.configure(None)


@pytest.fixture
def contained_env(monkeypatch):
    """build(home) -> the environment of an ordinary contained child, exactly what code_run /
    app_test / app_run pass in production (_common.isolated_env), never the developer's whole
    environment. The parent seed is set first and asserted absent from every env built."""
    from jarvis_platform.tools import _common
    monkeypatch.setenv(PARENT_SEED, PARENT_SEED_VALUE)

    def build(home):
        env = _common.isolated_env(str(home))
        assert PARENT_SEED not in env and PARENT_SEED_VALUE not in str(env)
        return env
    return build


@pytest.fixture
def terminal_pytest_env(monkeypatch):
    """build(private) -> the environment of the approved (terminal_admin) pytest child: the
    production terminal.terminal_env() plus the private HOME and temp overrides terminal.py
    applies. The parent seed is set first and asserted absent from every env built."""
    from jarvis_platform.tools import terminal
    monkeypatch.setenv(PARENT_SEED, PARENT_SEED_VALUE)

    def build(private):
        private = str(private)
        env = terminal.terminal_env()
        env.update({"HOME": private, "USERPROFILE": private, "TEMP": private, "TMP": private,
                    "TMPDIR": private})
        assert PARENT_SEED not in env and PARENT_SEED_VALUE not in str(env)
        return env
    return build
