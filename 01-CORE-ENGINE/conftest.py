"""Suite-wide test seam (CONTRACT-B6-R1 r2.1, F-5; WP-C).

It lives at the 01-CORE-ENGINE root (moved from tests/conftest.py, REVIEW-C2
M-1) so it covers every pytest.ini testpath: tests/ AND capabilities/tests/.

core.state_client.r1_required() selects R1 mode when JARVIS_STATE is set or
the host's /etc/jarvis/safety-manifest.json is protocol 2. The hermetic suite
must not depend on the host: this autouse fixture points the manifest probe at
a path that does not exist and removes JARVIS_STATE from the test process
environment, unless a test is marked ``@pytest.mark.real_manifest_probe``.
Tests that exercise R1 set JARVIS_STATE (and, where needed, the probe)
explicitly. Production code has no environment or argument override for the
probe (same pattern as the existing ``binding.ANCHOR`` patching in tests).
"""

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_manifest_probe: do not redirect core.state_client.MANIFEST_PROBE (F-5 seam)",
    )


@pytest.fixture(scope="session")
def _absent_manifest_probe(tmp_path_factory):
    return str(tmp_path_factory.mktemp("no-manifest") / "absent" / "safety-manifest.json")


@pytest.fixture(autouse=True)
def _r1_manifest_probe_seam(request, _absent_manifest_probe):
    # A private MonkeyPatch, not the shared ``monkeypatch`` fixture: requesting
    # that fixture here would instantiate it before every module's own autouse
    # fixtures, so its undo would run AFTER their teardown and change their
    # cleanup order (seen in tests/platform/daemon/test_halt_watcher_wp05.py).
    if request.node.get_closest_marker("real_manifest_probe") is not None:
        yield
        return
    from core import state_client
    patch = pytest.MonkeyPatch()
    patch.setattr(state_client, "MANIFEST_PROBE", _absent_manifest_probe)
    patch.delenv("JARVIS_STATE", raising=False)
    try:
        yield
    finally:
        patch.undo()
