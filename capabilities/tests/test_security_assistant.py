from capabilities.security_assistant import scan_for_hardcoded_secrets, run_interpreter_trace


def test_detects_a_planted_aws_key(tmp_path):
    f = tmp_path / "config.py"
    f.write_text("AWS_KEY = 'AKIAABCDEFGHIJKLMNOP'\n")
    findings = scan_for_hardcoded_secrets(str(tmp_path))
    assert any(x.kind == "aws_access_key" for x in findings)


def test_detects_generic_assigned_secret(tmp_path):
    f = tmp_path / "settings.py"
    f.write_text('api_key = "sk-thisisnotarealsecretbutlongenough"\n')
    findings = scan_for_hardcoded_secrets(str(tmp_path))
    assert any(x.kind == "generic_assigned_secret" for x in findings)


def test_no_false_positive_on_short_benign_assignment(tmp_path):
    f = tmp_path / "clean.py"
    f.write_text("password = None\ntoken = get_token()\n")
    findings = scan_for_hardcoded_secrets(str(tmp_path))
    assert findings == []


def test_real_interpreter_trace_invocation_against_this_repo():
    import os
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    output = run_interpreter_trace(repo_root)
    assert "CRITICAL" in output
    assert "0" in output.split("CRITICAL:")[1].split()[0]
