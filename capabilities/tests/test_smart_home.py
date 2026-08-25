from capabilities.smart_home import scan_for_devices


def test_scan_completes_without_error_and_returns_a_list():
    """Does not assert any devices are found — this environment genuinely
    has none reachable (verified live, see CAMPAIGN_REPORT). Asserts only
    that the real socket/multicast code path runs and returns cleanly."""
    result = scan_for_devices(timeout=1.5)
    assert isinstance(result, list)
