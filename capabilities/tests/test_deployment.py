from capabilities.deployment import build_artifact, deploy, verify_running, teardown


def test_real_deploy_verify_teardown_lifecycle(tmp_path):
    artifact = build_artifact(str(tmp_path))
    proc = deploy(artifact, 8898)
    try:
        assert verify_running(8898, timeout=10.0) is True
        assert proc.poll() is None  # genuinely still running as its own process
    finally:
        teardown(proc)
    assert proc.poll() is not None  # genuinely exited


def test_verify_fails_fast_for_nothing_listening():
    assert verify_running(8897, timeout=1.0) is False
