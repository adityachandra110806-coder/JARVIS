"""JV-SEC-2321 / JV-SEC-1702 (COUNCIL-fix1215-w1 item 10, option (b); owner Decision 70):
truthful WSL2 advisory labels through ONE protected host-detection helper.

The host is simulated through the helper's own inputs (the kernel-release path, the marker paths,
the WSL environment names and the is-Linux probe), so the cases run on Windows and on Linux.
None of this is evidence about a real WSL2 host: the live preflight is FIXED-UNVERIFIED-ON-HOST.

core/safety.py and core/audit_log.py are not touched: the kill-switch and audit-log qualifiers
are added at bootstrap's reporting boundary."""
import os

import pytest

from core import bootstrap
from jarvis_platform.report import morning
from security import path_containment as pc
from security.scope_guard import FORBIDDEN_RELATIVE, ScopeGuard
from tests._cp0708_service_worker import setup_enrollment

WSL2_RELEASE = "5.15.167.4-microsoft-standard-WSL2\n"
PLAIN_RELEASE = "6.8.0-45-generic\n"
KS_ENFORCED = "ENFORCED: protected HALT passed local identity and writability checks"
SG_ENFORCED = "ENFORCED: known protected paths passed writability checks"


def _host(monkeypatch, tmp_path, release, *, linux=True):
    """Simulate a host. release=None means the kernel-release file cannot be read."""
    path = tmp_path / "osrelease"
    if release is not None:
        path.write_text(release, encoding="ascii")
    monkeypatch.setattr(pc, "_is_linux", lambda: linux)
    monkeypatch.setattr(pc, "_OSRELEASE_PATH", str(path))
    monkeypatch.setattr(pc, "_WSL_MARKER_PATHS", ())
    for name in ("WSL_INTEROP", "WSL_DISTRO_NAME"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def wsl2(monkeypatch, tmp_path):
    _host(monkeypatch, tmp_path, WSL2_RELEASE)


@pytest.fixture
def plain(monkeypatch, tmp_path):
    _host(monkeypatch, tmp_path, PLAIN_RELEASE)


@pytest.fixture
def unreadable(monkeypatch, tmp_path):
    _host(monkeypatch, tmp_path, None)


# ------------------------------------------------------------------ the one helper
def test_helper_detects_wsl2_from_the_kernel_release(wsl2):
    assert pc.host_root_boundary() == pc.HOST_WSL2 == "wsl2-windows-user"
    report = pc.host_boundary_report()
    assert report["enforced_against"] == "linux-service-accounts-only"
    assert report["host_boundary_qualifier"].startswith("HOST BOUNDARY (WSL2): ENFORCED against the Linux service accounts only")
    assert "ADVISORY against the Windows user" in report["host_boundary_qualifier"]
    assert "wsl -u root" in report["host_boundary_qualifier"]


def test_helper_reports_plain_linux_without_a_qualifier(plain):
    assert pc.host_boundary_report() == {"host_root_boundary": "linux",
                                         "enforced_against": "local-unprivileged-accounts",
                                         "host_boundary_qualifier": ""}


def test_helper_reports_unreadable_linux_host_data_as_unverified(unreadable):
    report = pc.host_boundary_report()
    assert report["host_root_boundary"] == pc.HOST_UNVERIFIED == "unverified-linux-host"
    assert report["enforced_against"] == "linux-service-accounts-only"
    assert report["host_boundary_qualifier"].startswith("HOST BOUNDARY UNVERIFIED: ")
    assert "ADVISORY" in report["host_boundary_qualifier"]


def test_helper_reports_an_empty_kernel_release_as_unverified(monkeypatch, tmp_path):
    _host(monkeypatch, tmp_path, "\n")
    assert pc.host_root_boundary() == pc.HOST_UNVERIFIED


def test_helper_reports_a_failing_platform_probe_as_unverified(monkeypatch, tmp_path):
    _host(monkeypatch, tmp_path, PLAIN_RELEASE)

    def broken():
        raise OSError("uname failed")

    monkeypatch.setattr(pc, "_is_linux", broken)
    assert pc.host_root_boundary() == pc.HOST_UNVERIFIED


def test_helper_off_linux_adds_no_qualifier(monkeypatch, tmp_path):
    _host(monkeypatch, tmp_path, WSL2_RELEASE, linux=False)
    assert pc.host_boundary_report() == {"host_root_boundary": "not-linux", "enforced_against": "not-applicable",
                                         "host_boundary_qualifier": ""}


@pytest.mark.parametrize("name", ["WSL_INTEROP", "WSL_DISTRO_NAME"])
def test_wsl_environment_only_ever_adds_the_qualification(monkeypatch, tmp_path, name):
    """A renamed WSL kernel still reports WSL2 when a WSL marker is present; and no environment
    value can turn a WSL2 kernel release into plain Linux."""
    _host(monkeypatch, tmp_path, PLAIN_RELEASE)
    monkeypatch.setenv(name, "jarvis-kernel")
    assert pc.host_root_boundary() == pc.HOST_WSL2
    _host(monkeypatch, tmp_path, WSL2_RELEASE)
    for key in ("WSL_INTEROP", "WSL_DISTRO_NAME", "JARVIS_HOST_BOUNDARY", "JARVIS_HOST_CLASS"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("JARVIS_HOST_BOUNDARY", "linux")
    assert pc.host_root_boundary() == pc.HOST_WSL2


def test_wsl_marker_path_reports_wsl2_on_a_renamed_kernel(monkeypatch, tmp_path):
    _host(monkeypatch, tmp_path, PLAIN_RELEASE)
    marker = tmp_path / "WSLInterop"
    marker.write_text("")
    monkeypatch.setattr(pc, "_WSL_MARKER_PATHS", (str(tmp_path / "absent"), str(marker)))
    assert pc.host_root_boundary() == pc.HOST_WSL2


def test_no_helper_function_takes_the_answer_as_an_argument():
    import inspect
    assert list(inspect.signature(pc.host_root_boundary).parameters) == []
    assert list(inspect.signature(pc.host_boundary_report).parameters) == []
    assert list(inspect.signature(pc.qualify_enforcement_report).parameters) == ["report"]


def test_qualify_leaves_an_advisory_verdict_and_os_enforced_alone(wsl2):
    advisory = {"os_enforced": False, "verdict": "ADVISORY ONLY: this process can modify its own halt file."}
    assert pc.qualify_enforcement_report(advisory) == {
        **advisory, "host_root_boundary": "wsl2-windows-user", "enforced_against": "linux-service-accounts-only"}
    enforced = {"os_enforced": True, "verdict": KS_ENFORCED, "halt_file": "/etc/jarvis/HALT"}
    out = pc.qualify_enforcement_report(enforced)
    assert out["os_enforced"] is True and out["halt_file"] == "/etc/jarvis/HALT"
    assert out["verdict"].startswith(KS_ENFORCED + " | HOST BOUNDARY (WSL2): ")
    assert enforced["verdict"] == KS_ENFORCED                                   # input not mutated


# ------------------------------------------------------------------ ScopeGuard report
@pytest.fixture
def enforced_guard(tmp_path, monkeypatch):
    root = tmp_path / "host" / "srv" / "app"
    for rel in FORBIDDEN_RELATIVE:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    monkeypatch.setattr(pc, "current_euid", lambda: os.stat(str(root)).st_uid + 1)
    monkeypatch.setattr(os, "access", lambda path, mode, **kw: False)
    return ScopeGuard(str(root))


def test_scope_guard_report_on_wsl2_is_qualified(enforced_guard, wsl2):
    report = enforced_guard.enforcement_report()
    assert report["os_enforced"] is True                                        # unchanged
    assert report["host_root_boundary"] == "wsl2-windows-user"
    assert report["enforced_against"] == "linux-service-accounts-only"
    assert report["verdict"].startswith(SG_ENFORCED + " | HOST BOUNDARY (WSL2): ")
    assert "ADVISORY against the Windows user" in report["verdict"]


def test_scope_guard_report_on_plain_linux_is_unchanged(enforced_guard, plain):
    report = enforced_guard.enforcement_report()
    assert report["os_enforced"] is True and report["verdict"] == SG_ENFORCED
    assert report["host_root_boundary"] == "linux"
    assert report["enforced_against"] == "local-unprivileged-accounts"


def test_scope_guard_report_with_unreadable_host_data_is_qualified_as_unverified(enforced_guard, unreadable):
    report = enforced_guard.enforcement_report()
    assert report["os_enforced"] is True
    assert report["host_root_boundary"] == "unverified-linux-host"
    assert report["verdict"].startswith(SG_ENFORCED + " | HOST BOUNDARY UNVERIFIED: ")


def test_scope_guard_advisory_verdict_on_wsl2_is_not_dressed_up(tmp_path, wsl2, monkeypatch):
    root = tmp_path / "app"
    (root / "core").mkdir(parents=True)
    (root / "core" / "safety.py").write_text("x")
    monkeypatch.setattr(os, "access", lambda path, mode, **kw: True)
    report = ScopeGuard(str(root)).enforcement_report()
    assert report["os_enforced"] is False
    assert report["verdict"].startswith("ADVISORY ONLY") and "HOST BOUNDARY" not in report["verdict"]
    assert report["host_root_boundary"] == "wsl2-windows-user"


# ------------------------------------------------------------------ bootstrap and preflight
@pytest.fixture
def runtime_env(tmp_path, monkeypatch):
    base = tmp_path / "rt"
    app, data, halt_dir = base / "app", base / "data", base / "halt"
    (app / "workspace").mkdir(parents=True)
    data.mkdir()
    halt_dir.mkdir()
    for key, value in {"JARVIS_HOME": base, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                       "JARVIS_DATA": data, "JARVIS_HALT_FILE": halt_dir / "HALT",
                       "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                       "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                       "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    setup_enrollment(data / "jarvis_safety.db", halt_dir / "HALT", monkeypatch)
    return base


def _preflight(monkeypatch, tmp_path, release, *, nominal):
    _host(monkeypatch, tmp_path, release)
    rt = bootstrap.Runtime()
    if nominal:
        monkeypatch.setattr(rt.kill_switch, "enforcement_report",
                            lambda: {"os_enforced": True, "verdict": KS_ENFORCED})
        monkeypatch.setattr(rt.scope_guard, "enforcement_report",
                            lambda: pc.qualify_enforcement_report({"os_enforced": True, "verdict": SG_ENFORCED}))
    return rt.preflight()


@pytest.mark.parametrize("nominal", [False, True])
def test_preflight_blockers_and_checks_are_identical_on_wsl2_and_plain_linux(runtime_env, tmp_path, monkeypatch, nominal):
    """The labels never add, remove or reword a blocker, and never change a check or go/no-go."""
    plain_report = _preflight(monkeypatch, tmp_path, PLAIN_RELEASE, nominal=nominal)
    wsl_report = _preflight(monkeypatch, tmp_path, WSL2_RELEASE, nominal=nominal)
    unverified_report = _preflight(monkeypatch, tmp_path, None, nominal=nominal)
    for other in (wsl_report, unverified_report):
        assert other["blockers"] == plain_report["blockers"]
        assert other["checks"] == plain_report["checks"]
        assert other["go"] is plain_report["go"] is False
    assert plain_report["blockers"], "this unhardened test host has blockers"
    if not nominal:        # the real, advisory reports of this host: both enforcement blockers kept
        assert any(b.startswith("kill switch is advisory: ") for b in wsl_report["blockers"])
        assert any(b.startswith("scope guard is advisory: ") for b in wsl_report["blockers"])
        assert wsl_report["checks"]["kill_switch_os_enforced"] is False


def test_preflight_report_on_wsl2_qualifies_kill_switch_scope_guard_and_audit_log(runtime_env, tmp_path, monkeypatch):
    report = _preflight(monkeypatch, tmp_path, WSL2_RELEASE, nominal=True)
    assert report["host_boundary"]["host_root_boundary"] == "wsl2-windows-user"
    for section in ("kill_switch", "scope_guard", "audit_log"):
        assert report[section]["host_root_boundary"] == "wsl2-windows-user", section
        assert report[section]["enforced_against"] == "linux-service-accounts-only", section
        assert "HOST BOUNDARY (WSL2): ENFORCED against the Linux service accounts only" in report[section]["verdict"]
    assert report["kill_switch"]["verdict"].startswith(KS_ENFORCED)
    assert report["checks"]["kill_switch_os_enforced"] is True
    assert report["audit_log"]["verdict"].startswith("TAMPER-EVIDENT: ")
    assert "not tamper-proof" in report["audit_log"]["verdict"]


def test_preflight_report_on_plain_linux_has_no_qualifier(runtime_env, tmp_path, monkeypatch):
    report = _preflight(monkeypatch, tmp_path, PLAIN_RELEASE, nominal=True)
    assert report["host_boundary"] == {"host_root_boundary": "linux",
                                       "enforced_against": "local-unprivileged-accounts",
                                       "host_boundary_qualifier": ""}
    assert report["scope_guard"]["verdict"] == SG_ENFORCED
    assert "HOST BOUNDARY" not in report["kill_switch"]["verdict"]
    assert report["audit_log"]["verdict"] == bootstrap.AUDIT_LOG_TAMPER_NOTE


def test_preflight_report_with_unreadable_host_data_is_unverified(runtime_env, tmp_path, monkeypatch):
    report = _preflight(monkeypatch, tmp_path, None, nominal=True)
    for section in ("kill_switch", "scope_guard", "audit_log"):
        assert report[section]["host_root_boundary"] == "unverified-linux-host", section
        assert "HOST BOUNDARY UNVERIFIED: " in report[section]["verdict"], section


def test_preflight_kill_switch_section_on_wsl2_with_unprotected_safety_db_carries_both_disclosures(
        runtime_env, tmp_path, monkeypatch):
    """COUNCIL-fix1215-w13 item 1: simulated WSL2 and a safety DB this process can write. The SAME
    kill_switch section carries the safety-DB disclosure and the host qualifier; os_enforced and
    the blockers are those of plain Linux. Fails if either reporting transform is taken out."""
    plain_report = _preflight(monkeypatch, tmp_path, PLAIN_RELEASE, nominal=True)
    report = _preflight(monkeypatch, tmp_path, WSL2_RELEASE, nominal=True)
    ks = report["kill_switch"]
    assert ks["safety_db_source_enforced"] is False                 # the test store is writable here
    assert ks["host_root_boundary"] == "wsl2-windows-user"
    assert ks["enforced_against"] == "linux-service-accounts-only"
    assert ks["verdict"].startswith(KS_ENFORCED)
    assert bootstrap.SAFETY_DB_SOURCE_NOTE in ks["verdict"]
    assert "HOST BOUNDARY (WSL2): ENFORCED against the Linux service accounts only" in ks["verdict"]
    assert ks["os_enforced"] is True and report["checks"]["kill_switch_os_enforced"] is True
    assert report["blockers"] == plain_report["blockers"]
    assert not any(b.startswith("kill switch is advisory") for b in report["blockers"])


@pytest.mark.parametrize("command", ["preflight", "status"])
def test_bootstrap_cli_prints_the_host_boundary_only_when_it_applies(runtime_env, tmp_path, monkeypatch, capsys, command):
    _host(monkeypatch, tmp_path, PLAIN_RELEASE)
    plain_rc = bootstrap.main([command])
    plain_out = capsys.readouterr().out
    assert "host boundary" not in plain_out and "HOST BOUNDARY" not in plain_out
    _host(monkeypatch, tmp_path, WSL2_RELEASE)
    wsl_rc = bootstrap.main([command])
    wsl_out = capsys.readouterr().out
    assert wsl_rc == plain_rc                                                    # same exit status
    assert "host boundary: wsl2-windows-user (enforced against: linux-service-accounts-only)" in wsl_out
    assert "  HOST BOUNDARY (WSL2): ENFORCED against the Linux service accounts only; ADVISORY against the Windows user" in wsl_out
    assert "  applies to: kill switch, scope guard and audit log file ownership" in wsl_out
    # every line the plain host printed is still printed, in the same order
    kept = [ln for ln in wsl_out.splitlines() if "host boundary" not in ln and "HOST BOUNDARY" not in ln
            and not ln.startswith("  applies to: ")]
    assert [ln.split("(", 1)[0] for ln in kept if ln.startswith(("  [", "  - "))] == \
        [ln.split("(", 1)[0] for ln in plain_out.splitlines() if ln.startswith(("  [", "  - "))]


def test_host_boundary_lines_follow_preflight_passed_wording():
    lines = bootstrap.host_boundary_lines({"host_boundary": {
        "host_root_boundary": "wsl2-windows-user", "enforced_against": "linux-service-accounts-only",
        "host_boundary_qualifier": "HOST BOUNDARY (WSL2): x"}})
    assert lines == ["host boundary: wsl2-windows-user (enforced against: linux-service-accounts-only)",
                     "  HOST BOUNDARY (WSL2): x",
                     "  applies to: kill switch, scope guard and audit log file ownership"]
    assert bootstrap.host_boundary_lines({}) == []
    assert bootstrap.host_boundary_lines({"host_boundary": {"host_boundary_qualifier": ""}}) == []


# ------------------------------------------------------------------ Morning Report
def _empty_record():
    return {"task_id": "t-1", "ev": {"mission": None}, "chain": {"status": "INTACT", "reason": ""},
            "usage": None, "host_boundary": morning._host_boundary()}


def test_morning_report_header_names_the_wsl2_boundary(wsl2):
    text = morning.render_records(_empty_record(), now=0)
    lines = text.splitlines()
    title = lines.index("# Morning Report: task `t-1`")
    boundary = lines[title + 2]
    assert boundary.startswith("**HOST BOUNDARY, observed on this host when the report was made (not a record): "
                               "`wsl2-windows-user`.** ")
    assert "ENFORCED against the Linux service accounts only" in boundary
    assert "ADVISORY against the Windows user" in boundary
    assert "kill switch (HALT), the scope guard and the audit log" in boundary
    assert not morning.is_verified_line(boundary)                               # it is not a stored record


def test_morning_report_on_plain_linux_is_unchanged(plain):
    with_key = morning.render_records(_empty_record(), now=0)
    record = _empty_record()
    del record["host_boundary"]
    assert with_key == morning.render_records(record, now=0)
    assert "HOST BOUNDARY" not in with_key


def test_morning_report_with_unreadable_host_data_says_unverified(unreadable):
    text = morning.render_records(_empty_record(), now=0)
    assert "`unverified-linux-host`" in text and "HOST BOUNDARY UNVERIFIED" in text


def test_morning_report_verify_ignores_the_host_line_like_the_clock_footer(wsl2, monkeypatch, tmp_path):
    """The line is an observation of the rendering host, not a record: a report rendered on WSL2
    and re-checked on another host must not be called a record mismatch because of it."""
    on_wsl = morning.render_records(_empty_record(), now=0)
    _host(monkeypatch, tmp_path, PLAIN_RELEASE)
    on_plain = morning.render_records(_empty_record(), now=0)
    assert on_wsl != on_plain
    assert morning._comparable(on_wsl) == morning._comparable(on_plain)


def test_morning_report_still_renders_when_host_detection_fails(monkeypatch):
    def broken():
        raise RuntimeError("detection failed")

    monkeypatch.setattr(pc, "host_boundary_report", broken)
    host = morning._host_boundary()
    assert host["host_root_boundary"] == "unknown"
    assert "ADVISORY" in host["host_boundary_qualifier"]
