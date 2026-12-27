"""Tests for sequence steps 2-5 as specified by the ordering document."""

import io
import os
import tempfile
import textwrap
from pathlib import Path

import pytest

from tools import interpreter_trace
from core.autonomy import AutonomyDial, AutonomyLevel, AutonomyViolation
from core.recovery_authorization import (
    BlastRadius, RecoveryAuthorizer, RecoveryVerdict,
)
from core.safety import HaltSource, KillSwitch, SystemHalted
from tests._cp0708_service_worker import setup_enrollment
from tools.interpreter_trace import Severity, scan_file, scan_repo

T0 = 1_700_000_000.0


@pytest.fixture
def tmp():
    return tempfile.mkdtemp()


def _write(root, rel, code):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(textwrap.dedent(code))
    return path


# ==================================================== STEP 2: kill switch
# The ordering document adds requirements the previous plan did not state:
# the switch must work without LLM, network, UI, database, or JARVIS's
# cooperation, and a woken daemon must perform ZERO autonomous actions.

def test_works_with_no_database_at_all(tmp, monkeypatch):
    """'without database' is only satisfiable by fail-closed semantics."""
    db, halt = setup_enrollment(Path(tmp) / "data/s.db", Path(tmp) / "halt/HALT", monkeypatch)
    ks = KillSwitch(db, halt)
    assert ks.trip("halted").code == "TRIPPED"
    db.unlink()
    halt.touch()
    status = KillSwitch(db, halt).status()
    assert status.halted and HaltSource.HALT_FILE in status.sources


def test_works_with_no_network_or_llm(tmp):
    """Nothing in the halt path performs I/O beyond the local filesystem."""
    import core.safety as safety_mod
    src = open(safety_mod.__file__).read()
    for forbidden in ("requests", "urllib", "http.client", "socket", "openai", "ollama"):
        assert forbidden not in src, f"kill switch must not depend on {forbidden}"


def test_daemon_loop_performs_zero_actions_when_halted(tmp, monkeypatch):
    """The document's acceptance test, executed."""
    db, halt = setup_enrollment(Path(tmp) / "data/s.db", Path(tmp) / "halt/HALT", monkeypatch)
    ks = KillSwitch(db, halt)
    assert ks.permits_new_work()
    halt.touch()

    actions = []

    def daemon_tick():
        if not ks.permits_new_work():
            return "halted"
        actions.append("autonomous_action")
        return "worked"

    for _ in range(10):
        assert daemon_tick() == "halted"
    assert actions == [], "a halted daemon performed autonomous actions"


def test_dispatch_gate_raises_not_returns(tmp, monkeypatch):
    """A gate that returns False can be ignored by a caller that forgets to check."""
    db, halt = setup_enrollment(Path(tmp) / "data/s.db", Path(tmp) / "halt/HALT", monkeypatch)
    ks = KillSwitch(db, halt)
    ks.assert_running()
    halt.touch()
    with pytest.raises(SystemHalted):
        ks.assert_running("task dispatch")


# =============================================== STEP 3: interpreter trace

def test_detects_shell_true(tmp):
    p = _write(tmp, "tools/terminal.py", """
        import subprocess
        def run(command):
            return subprocess.run(command, shell=True)
    """)
    findings, _ = scan_file(p)
    assert any(f.severity == Severity.CRITICAL.value for f in findings)


def test_detects_payload_to_os_system(tmp):
    p = _write(tmp, "exec.py", """
        import os
        def execute(payload):
            cmd = payload["command"]
            os.system(cmd)
    """)
    findings, _ = scan_file(p)
    crit = [f for f in findings if f.severity == Severity.CRITICAL.value]
    assert crit, "payload -> variable -> os.system must be traced"
    assert "command" in crit[0].tainted_by


def test_traces_through_reassignment(tmp):
    """Grep on 'command' would miss this; the tracer follows the rename."""
    p = _write(tmp, "exec.py", """
        import subprocess
        def execute(input_payload):
            a = input_payload.get("cmd")
            b = a
            c = f"bash -c {b}"
            subprocess.Popen(c, shell=True)
    """)
    findings, _ = scan_file(p)
    assert any(f.severity == Severity.CRITICAL.value for f in findings)


def test_detects_eval_and_pickle(tmp):
    p = _write(tmp, "bad.py", """
        import pickle
        def a(code): return eval(code)
        def b(body): return pickle.loads(body)
    """)
    findings, _ = scan_file(p)
    sinks = {f.sink for f in findings}
    assert "eval" in sinks and "pickle.loads" in sinks


def test_yaml_safe_loader_is_not_flagged(tmp):
    p = _write(tmp, "ok.py", """
        import yaml
        def load(body):
            return yaml.load(body, Loader=yaml.SafeLoader)
    """)
    findings, _ = scan_file(p)
    assert not [f for f in findings if f.sink == "yaml.load"]


def test_default_open_read_has_same_severity_as_explicit_read(tmp):
    p = _write(tmp, "reads.py", """
        def read(payload):
            path = payload["path"]
            open(path).read()
            open(path, "r").read()
            open(path, "w").write("text")
            open(path, mode="w").write("text")
    """)
    findings, _ = scan_file(p)
    reads = [f for f in findings if f.sink == "open"]
    assert [f.severity for f in reads] == [
        Severity.MEDIUM.value, Severity.MEDIUM.value,
        Severity.HIGH.value, Severity.HIGH.value,
    ]
    assert reads[0].tainted_by == reads[1].tainted_by


@pytest.mark.parametrize("scope", ["def inner():", "async def inner():", "class Inner:"])
def test_nested_scope_taint_does_not_leak_to_enclosing_scope(tmp, scope):
    p = _write(tmp, "scopes.py", f"""
        def outer(payload):
            retained = payload["command"]
            {scope}
                local_only = retained
                eval(local_only)
            eval(local_only)
            eval(retained)
    """)
    findings, _ = scan_file(p)
    outer = [f for f in findings if f.function == "outer" and f.sink == "eval"]
    assert [f.line for f in outer] == [6, 8]
    assert all("command" in f.tainted_by for f in outer)


def test_parameterized_sql_is_not_flagged(tmp):
    p = _write(tmp, "ok.py", """
        def q(conn, query):
            return conn.execute("SELECT * FROM t WHERE x = ?", (query,))
    """)
    findings, _ = scan_file(p)
    assert not [f for f in findings if f.sink == "execute"]


def test_detects_tainted_unparameterized_executemany(tmp):
    """executemany was listed in RECEIVER_CONSTRAINED but never in SINKS
    itself, so _match_sink()'s loop (which only iterates SINKS) could never
    even reach the receiver check for it -- a batch, unparameterized,
    tainted SQL call went completely unflagged regardless of taint."""
    p = _write(tmp, "batch.py", """
        def insert_rows(conn, payload):
            rows = payload["rows"]
            conn.executemany(f"INSERT INTO t VALUES ({rows})", rows)
    """)
    findings, _ = scan_file(p)
    assert any(f.sink == "executemany" for f in findings), (
        "a tainted, unparameterized executemany() call must be flagged"
    )


def test_detects_execute_on_underscore_conn_receiver(tmp):
    """DB_RECEIVERS was an exact-match-only set; a receiver name it doesn't
    literally contain (e.g. `self._conn()`, the exact pattern this repo's
    own core/audit_log.py already uses) silently bypassed SQL-injection
    detection entirely, regardless of taint."""
    p = _write(tmp, "underscore_conn.py", """
        class Store:
            def _conn(self):
                ...
            def insert(self, payload):
                value = payload["value"]
                self._conn().execute(f"INSERT INTO t VALUES ({value})")
    """)
    findings, _ = scan_file(p)
    assert any(f.sink == "execute" for f in findings), (
        "a tainted, unparameterized execute() on a self._conn() receiver "
        "must be flagged, not silently dropped for an unrecognized "
        "receiver name"
    )


def test_execute_on_an_unrelated_receiver_is_still_not_flagged(tmp):
    """RECEIVER_CONSTRAINED's whole purpose (a template renderer's
    execute() should not be reported as SQL execution) must still hold
    after broadening DB_RECEIVERS matching to substrings -- a receiver
    name with no DB-ish keyword in it at all is still not a match."""
    p = _write(tmp, "template.py", """
        def render(renderer, payload):
            template = payload["template"]
            renderer.execute(template)
    """)
    findings, _ = scan_file(p)
    assert not [f for f in findings if f.sink == "execute"]


def test_typed_constrained_executor_is_clean(tmp):
    """The architecture the document asks for should produce no findings."""
    p = _write(tmp, "good.py", """
        ALLOWED = {"restart": ["systemctl", "restart"], "status": ["systemctl", "status"]}
        import subprocess
        def execute(action, unit):
            if action not in ALLOWED:
                raise ValueError("unknown action")
            if not unit.isalnum():
                raise ValueError("bad unit")
            return subprocess.run(ALLOWED[action] + [unit], shell=False)
    """)
    findings, _ = scan_file(p)
    assert not [f for f in findings if f.severity == Severity.CRITICAL.value]


def test_repo_scan_skips_tests_and_sorts_by_severity(tmp):
    _write(tmp, "app/exec.py", "import os\ndef r(command):\n    os.system(command)\n")
    _write(tmp, "app/net.py", "import requests\ndef g(url):\n    requests.get(url)\n")
    _write(tmp, "tests/test_x.py", "import os\ndef t(command):\n    os.system(command)\n")
    findings = scan_repo(tmp)
    # Council w63-2: inspect the components relative to the fixture root, not a
    # substring of the absolute path (a temp path containing "tests" broke it).
    assert all("tests" not in os.path.relpath(f.file, tmp).split(os.sep) for f in findings)
    assert findings[0].severity == Severity.CRITICAL.value


def test_repo_scan_root_below_an_ancestor_named_tests_still_reports(tmp):
    """Council w63-2: an ancestor of the scan root named `tests` must not prune the
    whole tree (the old check read every absolute component and reported zero
    findings, a false "clean"). Test directories below the root stay excluded."""
    root = os.path.join(tmp, "tests", "proj")
    _write(root, "app/exec.py", "import os\ndef r(command):\n    os.system(command)\n")
    _write(root, "tests/helper.py", "import os\ndef h(command):\n    os.system(command)\n")
    findings = scan_repo(root)
    rel = [os.path.relpath(f.file, root).split(os.sep) for f in findings]
    assert ["app", "exec.py"] in rel, "the production file under the root must be scanned"
    assert findings[0].severity == Severity.CRITICAL.value
    assert all(parts[0] != "tests" for parts in rel), "a tests/ descendant stays excluded"
    # skip_tests=False still scans the test descendant.
    every = [os.path.relpath(f.file, root).split(os.sep) for f in scan_repo(root, skip_tests=False)]
    assert ["tests", "helper.py"] in every and ["app", "exec.py"] in every


def test_repo_scan_explicit_root_named_tests_is_scanned_in_every_form(tmp, monkeypatch):
    """Council w67-1 (ratifies w63-2, X23-1): with skip_tests=True an explicitly selected
    scan root named `tests` is scanned under the existing file filters, whether it is given
    as an absolute path, a relative path or `.` from inside it. Test-directory pruning
    applies only to descendants: an eligible file in a nested `tests` directory is excluded."""
    sink = "import os\ndef r(command):\n    os.system(command)\n"
    parent = os.path.join(tmp, "proj")
    root = os.path.join(parent, "tests")
    _write(root, "exec_root.py", sink)          # eligible, AT the root: must be reported
    _write(root, "tests/nested_helper.py", sink)  # eligible name, NESTED tests dir: excluded
    _write(root, "test_by_name.py", sink)        # the existing file-name filter still applies
    root_abs = os.path.abspath(root)

    def scanned(form):
        findings = scan_repo(form, skip_tests=True)
        rel = [os.path.relpath(os.path.abspath(f.file), root_abs).split(os.sep) for f in findings]
        return findings, rel

    results = {}
    monkeypatch.chdir(parent)
    results["absolute"] = scanned(root_abs)
    results["relative"] = scanned("tests")
    monkeypatch.chdir(root)
    results["dot"] = scanned(".")
    wrong = {}
    for form, (findings, rel) in results.items():
        at_root = [f for f, parts in zip(findings, rel) if parts == ["exec_root.py"]]
        problems = []
        if not any(f.severity == Severity.CRITICAL.value for f in at_root):
            problems.append("no CRITICAL finding from exec_root.py")
        if any(parts[0] == "tests" for parts in rel):
            problems.append("nested tests/ file reported")
        if ["test_by_name.py"] in rel:
            problems.append("test_*.py file reported")
        if problems:
            wrong[form] = problems
    assert wrong == {}, f"scan forms that did not scan the explicit tests root: {wrong}"
    # Control: the nested file is real scanner input when tests are not skipped.
    every = [os.path.relpath(os.path.abspath(f.file), root_abs).split(os.sep)
             for f in scan_repo(root_abs, skip_tests=False)]
    assert ["tests", "nested_helper.py"] in every and ["exec_root.py"] in every


def test_repo_scan_prunes_stale_copies_but_honors_explicit_root(tmp_path):
    source = 'def read(path):\n    open(path)\n'
    # .claude/hooks hold active guard scripts and stay in scope (review R-f127-fix-r1).
    production = {"app/attest_signing.py", "app/archive_20260911/module.py",
                  ".claude/hooks/guard_commands.py",
                  # ordinary source that only resembles a temp name (review r5)
                  "users_appdata_local_templates/module.py",
                  "UsersAppDataLocalTemplates/module.py",
                  # a nested 'workspace' package is ordinary source
                  "app/workspace/module.py",
                  # *_test.py outside a tests folder is ordinary source (Council w88-1)
                  "app/read_test.py"}
    tests = {"app/test_read.py", "app/tests/read_test.py", "app/tests/helpers.py"}
    copies = {".worktrees/branch", ".claude/worktrees/branch", ".review_20260911_baseline",
              "03-WORKSPACE-AND-SCRATCH/copy", "05-BACKUP-ARCHIVES/copy",
              # undated root-level hidden scratch copies (review R-f127-fix-r2)
              ".f041_after_tmp", ".review_fix_full_01",
              # flattened pytest temp trees at the root (review R-f127-fix-r4)
              "UsersDELLAppDataLocalTempjarvis_f040_after_78935e9105fe4e51b0e2ce5a4759e6fe",
              # runtime scratch named by the layout (review R-f127-fix-r5)
              "workspace/check_20260912_094953", "01-CORE-ENGINE/workspace/tmp"}
    for rel in production | tests | {f"{copy}/stale.py" for copy in copies}:
        _write(tmp_path, rel, source)

    def paths(findings):
        return {Path(f.file).relative_to(tmp_path).as_posix() for f in findings}

    assert paths(scan_repo(tmp_path)) == production
    assert paths(scan_repo(str(tmp_path), skip_tests=False)) == production | tests
    for copy in copies:
        assert paths(scan_repo(str(tmp_path / copy))) == {f"{copy}/stale.py"}
    # A trailing separator on the root must not change pruning (review R-f127-fix-r2).
    assert paths(scan_repo(str(tmp_path) + os.sep)) == production
    assert paths(scan_repo(str(tmp_path / ".claude") + os.sep)) == {".claude/hooks/guard_commands.py"}
    # Scanning "." from inside .claude must still prune its worktrees (review R-f127-fix-r3).
    old_cwd = os.getcwd()
    try:
        os.chdir(tmp_path / ".claude")
        found = {Path(f.file).as_posix() for f in scan_repo(".")}
    finally:
        os.chdir(old_cwd)
    assert found == {"hooks/guard_commands.py"}


@pytest.mark.parametrize("read_fails", [False, True])
def test_scan_file_closes_source(monkeypatch, read_fails):
    class Source(io.StringIO):
        def read(self):
            if read_fails:
                raise OSError("read failed")
            return super().read()

    source = Source("def read(path):\n    open(path)\n")
    monkeypatch.setattr(interpreter_trace, "open", lambda *args, **kwargs: source, raising=False)
    findings, _ = scan_file("source.py")
    assert source.closed
    assert [f.severity for f in findings] == [
        Severity.INFO.value if read_fails else Severity.MEDIUM.value,
    ]


def test_unparsable_file_is_reported_not_skipped_silently(tmp):
    p = _write(tmp, "broken.py", "def f(:\n")
    findings, _ = scan_file(p)
    assert findings and findings[0].severity == Severity.INFO.value


# ============================================ STEP 5: recovery authorization

def test_unlisted_service_requires_approval():
    a = RecoveryAuthorizer(pre_authorized={"demo"}, clock=lambda: T0)
    d = a.authorize("nginx")
    assert d.verdict is RecoveryVerdict.REQUIRES_APPROVAL
    assert d.risk_tier == 3


def test_pre_authorized_service_is_tier_2():
    a = RecoveryAuthorizer(pre_authorized={"demo"}, clock=lambda: T0)
    d = a.authorize("demo")
    assert d.verdict is RecoveryVerdict.AUTO_APPROVED
    assert d.risk_tier == 2 and d.may_act_unattended


def test_permanent_deny_cannot_be_configured_around():
    """Even explicitly pre-authorized, the audit log must never be auto-restarted."""
    a = RecoveryAuthorizer(pre_authorized={"audit", "postgres"}, clock=lambda: T0)
    for svc in ("audit", "postgres"):
        assert a.authorize(svc).verdict is RecoveryVerdict.FORBIDDEN


def test_jarvis_cannot_auto_recover_itself():
    a = RecoveryAuthorizer(pre_authorized={"jarvis"}, clock=lambda: T0)
    assert a.authorize("jarvis").verdict is RecoveryVerdict.FORBIDDEN


def test_width_limit_stops_a_multi_service_incident():
    """Three services failing at once is an incident, not three restart jobs."""
    now = [T0]
    a = RecoveryAuthorizer(
        pre_authorized={"a", "b", "c"},
        radius=BlastRadius(max_distinct_services_per_window=2),
        clock=lambda: now[0],
    )
    a.record_recovery("a")
    a.record_recovery("b")
    assert a.authorize("c").verdict is RecoveryVerdict.REQUIRES_APPROVAL
    assert a.authorize("a").verdict is RecoveryVerdict.AUTO_APPROVED  # already counted


def test_total_limit_stops_a_restart_storm():
    a = RecoveryAuthorizer(
        pre_authorized={"a"},
        radius=BlastRadius(max_distinct_services_per_window=5,
                           max_total_recoveries_per_window=3),
        clock=lambda: T0,
    )
    for _ in range(3):
        a.record_recovery("a")
    assert a.authorize("a").verdict is RecoveryVerdict.REQUIRES_APPROVAL


def test_failed_attempts_still_consume_blast_radius():
    a = RecoveryAuthorizer(
        pre_authorized={"a", "b"},
        radius=BlastRadius(max_distinct_services_per_window=1),
        clock=lambda: T0,
    )
    a.record_recovery("a")   # this attempt failed; it still perturbed the system
    assert a.authorize("b").verdict is RecoveryVerdict.REQUIRES_APPROVAL


def test_window_expiry_restores_budget():
    now = [T0]
    a = RecoveryAuthorizer(
        pre_authorized={"a", "b"},
        radius=BlastRadius(max_distinct_services_per_window=1, window_seconds=3600),
        clock=lambda: now[0],
    )
    a.record_recovery("a")
    assert a.authorize("b").verdict is RecoveryVerdict.REQUIRES_APPROVAL
    now[0] = T0 + 4000
    assert a.authorize("b").verdict is RecoveryVerdict.AUTO_APPROVED


def test_config_requires_explicit_opt_in():
    """Absence is not consent."""
    cfg = [
        {"service": "demo", "auto_recover": True},
        {"service": "nginx"},
        {"service": "api", "auto_recover": False},
    ]
    a = RecoveryAuthorizer.from_config(cfg, clock=lambda: T0)
    assert a.pre_authorized == {"demo"}


def test_tier_3_denial_is_unattended_nowhere(tmp):
    """The two subsystems must agree: authorizer says Tier 3, dial refuses Tier 3."""
    auth = RecoveryAuthorizer(pre_authorized=set(), clock=lambda: T0)
    decision = auth.authorize("nginx")
    dial = AutonomyDial(os.path.join(tmp, "s.db"))
    dial.set_level(AutonomyLevel.ACT_AND_REPORT, "operator", operator=True)
    with pytest.raises(AutonomyViolation):
        dial.check_execution(decision.risk_tier, "recover nginx")

def test_repo_scan_keeps_nested_indirect_finding(tmp_path):
    # Review R-f127-fix-r6: forward(path) -> outer(path) -> inner() must still
    # yield the indirect HIGH for the caller, as on the base revision.
    _write(tmp_path, "app/mod.py",
           "import subprocess\n\ndef outer(path):\n    def inner():\n"
           "        subprocess.run(path)\n    inner()\n\ndef forward(path):\n    outer(path)\n")
    found = scan_repo(str(tmp_path))
    assert any(f.indirect and f.line == 9 and "outer" in f.sink for f in found)
    assert any(not f.indirect and f.function == "outer" for f in found)


def test_workspace_prune_follows_repo_layout_not_scan_root(tmp_path):
    # Review R-f127-fix-r6: a scan rooted at app/ keeps app/workspace.
    _write(tmp_path, "app/workspace/module.py", 'def read(path):\n    open(path)\n')
    found = {Path(f.file).relative_to(tmp_path).as_posix() for f in scan_repo(str(tmp_path / "app"))}
    assert found == {"app/workspace/module.py"}
