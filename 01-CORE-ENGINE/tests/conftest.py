"""Suite-wide test seam (CONTRACT-B6-R1 r2.1, F-5; WP-C).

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
def _r1_manifest_probe_seam(request, monkeypatch, _absent_manifest_probe):
    if request.node.get_closest_marker("real_manifest_probe") is not None:
        yield
        return
    from core import state_client
    monkeypatch.setattr(state_client, "MANIFEST_PROBE", _absent_manifest_probe)
    monkeypatch.delenv("JARVIS_STATE", raising=False)
    yield
