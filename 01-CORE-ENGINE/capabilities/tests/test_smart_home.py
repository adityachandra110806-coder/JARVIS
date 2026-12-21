import pytest

from capabilities.smart_home import scan_for_devices


# F-140 (owner decision 2026-12-04, option A): this sends a real SSDP multicast
# packet, so it is a live test. Under Stage 11's deny-by-default outbound UFW the
# send fails with "Operation not permitted". Run it with: pytest -m live
@pytest.mark.live
def test_scan_completes_without_error_and_returns_a_list():
    """Does not assert any devices are found — this environment genuinely
    has none reachable (verified live, see CAMPAIGN_REPORT). Asserts only
    that the real socket/multicast code path runs and returns cleanly."""
    result = scan_for_devices(timeout=1.5)
    assert isinstance(result, list)
