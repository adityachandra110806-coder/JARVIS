"""fix1215 W6b item 18 (COUNCIL-fix1215-w6b-RULING), JV-SEC-412: the eval harness says, in its
module docstring and in its CLI help, that direct provider calls are unmetered operator usage.
No provider client is created by these tests."""
import pytest

from jarvis_platform.eval import harness


@pytest.fixture
def no_providers(monkeypatch):
    def boom():
        raise AssertionError("a provider client was created")
    monkeypatch.setattr(harness, "PROVIDERS", {name: boom for name in harness.PROVIDERS})


def _flat(text):
    return " ".join((text or "").split())


def test_module_docstring_identifies_unmetered_operator_usage(no_providers):
    doc = _flat(harness.__doc__)
    assert "NOT BUDGET-METERED" in doc
    assert "called DIRECTLY" in doc and "unmetered operator usage" in doc
    assert "No BudgetGuard check" in doc


def test_cli_help_carries_the_same_notice(no_providers, capsys):
    with pytest.raises(SystemExit) as exc:
        harness.main(["--help"])
    assert exc.value.code == 0
    out = _flat(capsys.readouterr().out)
    assert "NOT BUDGET-METERED" in out and "unmetered operator usage" in out
    assert "not budget-metered" in out                           # on the --providers option too
