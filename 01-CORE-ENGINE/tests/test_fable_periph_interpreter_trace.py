"""A3 (fable squad 2026-10-18) -- tools/interpreter_trace.py: pytest coverage
for paths that had none (F-011 file-content tracking, one-hop indirect
propagation, yaml import verification, main() exit contract, sink matching
boundaries), plus xfail(strict=True) pins for taint paths that SHOULD be
reported and are not (was FINDING-CANDIDATE A3-FC-3, now linked in the
register to F-011 and F-070; the BOM case is F-110). The 'test_'-substring
case was a strict xfail until F-127's fix and the BOM case until F-110's fix;
both are now ordinary regression tests. The remaining pins were closed on
fix/interpreter-trace-blind-spots (2026-12-06) and are now ordinary
regression tests, each with benign counterparts that must stay unreported.

PROPOSAL tests: new file only; no product code changed. Same fixture style as
tests/test_steps_2_5.py (real files in a temp dir, scanned by the real tool).
"""
import json
import os
import textwrap

import pytest

from tools import interpreter_trace as it
from tools.interpreter_trace import Severity, scan_file, scan_repo


def _write(root, rel, code, encoding="utf-8"):
    path = os.path.join(str(root), *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding=encoding) as f:
        f.write(textwrap.dedent(code))
    return path


def _sinks(findings):
    return [(f.severity, f.sink, f.line) for f in findings]


# ------------------------------------------ F-011 write-then-execute tracking


def test_with_open_write_then_execute_by_path_is_critical(tmp_path):
    p = _write(tmp_path, "w.py", """
        import os
        def handler(payload):
            with open("/tmp/job.sh", "w") as f:
                f.write(payload["script"])
            os.system("/tmp/job.sh")
    """)
    findings, _ = scan_file(p)
    hits = [f for f in findings if f.sink == "os.system"]
    assert len(hits) == 1
    assert hits[0].severity == Severity.CRITICAL.value
    assert hits[0].line == 6
    assert "written content from payload['script']" in hits[0].tainted_by
    assert "via f.write at line 5" in hits[0].tainted_by


def test_assigned_handle_and_name_path_are_tracked(tmp_path):
    p = _write(tmp_path, "w.py", """
        import subprocess
        def handler(payload):
            script_path = "/tmp/job.sh"
            fh = open(script_path, mode="wb")
            fh.write(payload["body"])
            subprocess.run(["bash", script_path])
    """)
    findings, _ = scan_file(p)
    hits = [f for f in findings if f.sink == "subprocess.run"]
    assert [h.line for h in hits] == [7]
    assert "-> path script_path -> this call" in hits[0].tainted_by


def test_read_mode_handle_does_not_taint_the_path(tmp_path):
    p = _write(tmp_path, "r.py", """
        import os
        def handler(payload):
            with open("/tmp/job.sh", "r") as f:
                f.write(payload["script"])
            os.system("/tmp/job.sh")
    """)
    findings, _ = scan_file(p)
    assert not [f for f in findings if f.sink == "os.system"]


def test_untainted_write_does_not_taint_the_path(tmp_path):
    p = _write(tmp_path, "c.py", """
        import os
        def handler(payload):
            with open("/tmp/job.sh", "w") as f:
                f.write("echo constant")
            os.system("/tmp/job.sh")
    """)
    findings, _ = scan_file(p)
    assert not [f for f in findings if f.sink == "os.system"]


def test_shadowed_open_disables_file_tracking_fail_closed_to_no_claim(tmp_path):
    # A locally defined open() is not the builtin; the tracker must not
    # claim file-content provenance through it (interpreter_trace.py:508-514).
    p = _write(tmp_path, "s.py", """
        import os
        def open(*a, **k):
            return None
        def handler(payload):
            with open("/tmp/job.sh", "w") as f:
                f.write(payload["script"])
            os.system("/tmp/job.sh")
    """)
    findings, _ = scan_file(p)
    assert not [f for f in findings if f.sink == "os.system"]


def test_file_facts_do_not_leak_between_functions(tmp_path):
    p = _write(tmp_path, "x.py", """
        import os
        def writer(payload):
            with open("/tmp/job.sh", "w") as f:
                f.write(payload["script"])
        def runner():
            os.system("/tmp/job.sh")
    """)
    findings, _ = scan_file(p)
    assert not [f for f in findings if f.sink == "os.system"]


# ------------------------------------------------------ one-hop indirect


def test_one_hop_indirect_reports_the_caller_only_for_sink_reaching_callee(tmp_path):
    _write(tmp_path, "app/m.py", """
        import os
        def helper(command):
            os.system(command)
        def benign(command):
            return len(command)
        def caller(payload):
            helper(payload["x"])
            benign(payload["y"])
    """)
    findings = scan_repo(str(tmp_path))
    indirect = [f for f in findings if f.indirect]
    assert [(f.severity, f.sink, f.line, f.function) for f in indirect] == [
        (Severity.HIGH.value, "-> helper()", 8, "(caller)")
    ]
    assert indirect[0].tainted_by == "payload['x']"


def test_one_hop_indirect_is_file_qualified(tmp_path):
    # A same-named safe helper in another file must not inherit the sink
    # status of a dangerous helper elsewhere (interpreter_trace.py:554-557).
    _write(tmp_path, "app/danger.py", """
        import os
        def helper(command):
            os.system(command)
    """)
    _write(tmp_path, "app/safe.py", """
        def helper(command):
            return command.upper()
        def caller(payload):
            helper(payload["x"])
    """)
    findings = scan_repo(str(tmp_path))
    assert not [f for f in findings if f.indirect]


# --------------------------------------------- yaml import identity (F-011)


@pytest.mark.parametrize("code,flagged", [
    ("""
        from yaml import SafeLoader
        import yaml
        def go(body):
            return yaml.load(body, Loader=SafeLoader)
    """, False),
    ("""
        import yaml
        def go(body):
            return yaml.load(body, Loader=yaml.CSafeLoader)
    """, False),
    ("""
        import yaml
        def go(body):
            return yaml.load(body, Loader=yaml.Loader)
    """, True),
    ("""
        import yaml
        class NotActuallySafeLoader(yaml.Loader):
            pass
        def go(body):
            return yaml.load(body, Loader=NotActuallySafeLoader)
    """, True),
    ("""
        import yaml
        import yaml
        def go(body):
            return yaml.load(body, Loader=yaml.SafeLoader)
    """, True),
    ("""
        import yaml
        def unrelated():
            yaml = None
        def go(body):
            return yaml.load(body, Loader=yaml.SafeLoader)
    """, True),
    ("""
        import yaml
        yaml.SafeLoader = yaml.Loader
        def go(body):
            return yaml.load(body, Loader=yaml.SafeLoader)
    """, True),
    ("""
        from yaml import *
        import yaml
        def go(body):
            return yaml.load(body, Loader=yaml.SafeLoader)
    """, True),
], ids=["from-import-safe", "csafe", "unsafe-loader", "fake-subclass",
        "duplicate-import", "rebinding-elsewhere", "attribute-rebind", "star-import"])
def test_yaml_safe_loader_exemption_requires_verified_identity(tmp_path, code, flagged):
    p = _write(tmp_path, "y.py", code)
    findings, _ = scan_file(p)
    hits = [f for f in findings if f.sink == "yaml.load"]
    assert bool(hits) is flagged
    if flagged:
        assert hits[0].severity == Severity.CRITICAL.value


# ------------------------------------------------------ sink matching rules


@pytest.mark.parametrize("dotted,expected", [
    ("os.system", "os.system"),
    ("x.os.system", "os.system"),
    ("notos.system", None),
    ("system", None),
    ("builtins.eval", "eval"),
    ("evaluate", None),
    ("conn.execute", "execute"),
    ("self._connection.execute", "execute"),
    ("renderer.execute", None),
    ("execute", "execute"),
    ("p.write_text", "write_text"),
    ("cursor.executescript", "executescript"),
    ("", None),
])
def test_match_sink_dotted_and_bare_rules(dotted, expected):
    match = it._match_sink(dotted)
    assert (match[0] if match else None) == expected


def test_shell_true_is_critical_even_without_taint(tmp_path):
    p = _write(tmp_path, "s.py", """
        import subprocess
        def go(unit):
            subprocess.run("systemctl status x", shell=True)
    """)
    findings, _ = scan_file(p)
    assert _sinks(findings) == [(Severity.CRITICAL.value, "subprocess.run", 4)]
    assert findings[0].note == "subprocess with shell=True"


def test_constant_sql_is_exempt_but_concatenated_sql_is_high(tmp_path):
    p = _write(tmp_path, "q.py", """
        def go(cursor, query):
            cursor.execute("SELECT 1")
            cursor.execute("SELECT * FROM t WHERE x = '" + query + "'")
    """)
    findings, _ = scan_file(p)
    assert _sinks(findings) == [(Severity.HIGH.value, "execute", 4)]


def test_taint_through_get_and_subscript_and_attribute(tmp_path):
    p = _write(tmp_path, "g.py", """
        import os
        def go(step, args):
            os.system(step.get("cmd"))
            os.system(args[0])
            os.popen(step.cmd)
    """)
    findings, _ = scan_file(p)
    assert [f.line for f in findings] == [4, 5, 6]
    assert findings[0].tainted_by == "step.get('cmd')"
    # Label fix 2026-12-08: an integer key renders as args[0] (was args['0']).
    assert findings[1].tainted_by == "args[0]"
    assert findings[2].tainted_by == "parameter 'step'"


def test_untainted_parameter_names_are_not_reported(tmp_path):
    p = _write(tmp_path, "u.py", """
        import os
        def go(unit_name):
            os.system(unit_name)
    """)
    findings, _ = scan_file(p)
    assert findings == []


# ------------------------------------------------------- scan_repo / main()


def test_scan_repo_excludes_vendor_dirs_and_includes_tests_on_request(tmp_path):
    code = "import os\ndef r(command):\n    os.system(command)\n"
    _write(tmp_path, ".venv/lib/x.py", code)
    _write(tmp_path, "node_modules/y.py", code)
    _write(tmp_path, "tests/test_z.py", code)
    _write(tmp_path, "app/a.py", code)
    names = sorted(os.path.basename(f.file) for f in scan_repo(str(tmp_path)))
    assert names == ["a.py"]
    names = sorted(os.path.basename(f.file)
                   for f in scan_repo(str(tmp_path), skip_tests=False))
    assert names == ["a.py", "test_z.py"]


def test_scan_repo_sorts_critical_high_medium_info(tmp_path):
    _write(tmp_path, "a_info.py", "def f(:\n")
    _write(tmp_path, "b_medium.py", "import requests\ndef g(url):\n    requests.get(url)\n")
    _write(tmp_path, "c_high.py", "def g(path):\n    open(path, 'w')\n")
    _write(tmp_path, "d_crit.py", "def g(code):\n    eval(code)\n")
    order = [f.severity for f in scan_repo(str(tmp_path))]
    assert order == ["CRITICAL", "HIGH", "MEDIUM", "INFO"]


def test_main_usage_error_returns_2(tmp_path, capsys):
    assert it.main([str(tmp_path / "missing")]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_main_clean_tree_returns_0_and_says_evidence_not_proof(tmp_path, capsys):
    _write(tmp_path, "ok.py", "def f(x):\n    return x\n")
    assert it.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "No candidate interpreter paths found." in out
    assert "EVIDENCE, NOT PROOF" in out


def test_main_critical_returns_1_and_says_stop(tmp_path, capsys):
    _write(tmp_path, "bad.py", "import os\ndef r(command):\n    os.system(command)\n")
    assert it.main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "CRITICAL: 1" in out and "STOP." in out


def test_main_high_only_returns_0(tmp_path, capsys):
    _write(tmp_path, "h.py", "def g(path):\n    open(path, 'w')\n")
    assert it.main([str(tmp_path)]) == 0
    assert "HIGH: 1" in capsys.readouterr().out


def test_main_json_is_machine_readable(tmp_path, capsys):
    _write(tmp_path, "bad.py", "import os\ndef r(command):\n    os.system(command)\n")
    assert it.main([str(tmp_path), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert [(d["severity"], d["sink"], d["line"], d["indirect"]) for d in data] == [
        ("CRITICAL", "os.system", 3, False)
    ]


# ----------------- A3-FC-3: formerly missed taint paths (were strict xfails;
# closed on fix/interpreter-trace-blind-spots, now ordinary regressions)

_MISSED = [
    pytest.param("""
        import subprocess as sp
        def run(command):
            sp.run(command, shell=True)
    """, id="module-alias"),
    pytest.param("""
        from os import system
        def run(command):
            system(command)
    """, id="from-import-system"),
    pytest.param("""
        from subprocess import run
        def go(command):
            run(command, shell=True)
    """, id="from-import-run-shell-true"),
    pytest.param("""
        import os
        def go(payload):
            c = "ls "
            c += payload["x"]
            os.system(c)
    """, id="augmented-assignment"),
    pytest.param("""
        import os
        def go(payload):
            for c in payload["cmds"]:
                os.system(c)
    """, id="for-loop-target"),
    pytest.param("""
        import os
        def go(payload):
            [os.system(c) for c in payload["cmds"]]
    """, id="comprehension-target"),
    pytest.param("""
        import os
        def go(payload):
            if (c := payload["x"]):
                os.system(c)
    """, id="walrus"),
    pytest.param("""
        import os
        def go(**kwargs):
            os.system(kwargs.pop("cmd"))
    """, id="kwargs-pop"),
    pytest.param("""
        import subprocess
        def go(command):
            subprocess.getoutput(command)
    """, id="subprocess-getoutput"),
    pytest.param("""
        import os
        def go(command):
            os.execvp(command, [command])
    """, id="os-execvp"),
    pytest.param("""
        import asyncio
        async def go(command):
            await asyncio.create_subprocess_shell(command)
    """, id="asyncio-shell"),
    pytest.param("""
        import yaml
        def go(body):
            yaml.unsafe_load(body)
    """, id="yaml-unsafe-load"),
    pytest.param("""
        import subprocess
        def go(x):
            subprocess.run("ls " + "x", shell=1)
    """, id="shell-truthy-non-True"),
    pytest.param("""
        import pathlib
        def go(payload):
            pathlib.Path(payload["path"]).open("w").write("a")
    """, id="tainted-receiver-path-open"),
    # Additional positives for the same rules (added with the fix).
    pytest.param("""
        import os
        def go(payload):
            os.spawnlp(os.P_WAIT, payload["x"], payload["x"])
    """, id="os-spawnlp"),
    pytest.param("""
        import subprocess
        def go(command):
            subprocess.getstatusoutput(command)
    """, id="subprocess-getstatusoutput"),
    pytest.param("""
        import asyncio
        async def go(command):
            await asyncio.create_subprocess_exec(command)
    """, id="asyncio-exec"),
    pytest.param("""
        import os
        def go(**kwargs):
            for k, v in kwargs.items():
                os.system(v)
    """, id="for-over-container-items"),
    pytest.param("""
        import os
        def go(payload):
            {k: os.system(v) for k, v in payload["m"].items()}
    """, id="dict-comprehension-target"),
    pytest.param("""
        import os
        def go(payload):
            [(c := x) for x in payload["cmds"]]
            os.system(c)
    """, id="walrus-in-comprehension-binds-outer"),
    pytest.param("""
        from yaml import unsafe_load as ul
        def go(body):
            ul(body)
    """, id="from-import-asname"),
    pytest.param("""
        import pathlib
        def go(path):
            pathlib.Path(path).unlink()
    """, id="tainted-receiver-unlink"),
]


@pytest.mark.parametrize("code", _MISSED)
def test_missed_taint_path_is_reported_high_or_critical(tmp_path, code):
    p = _write(tmp_path, "m.py", code)
    findings, _ = scan_file(p)
    assert any(f.severity in (Severity.CRITICAL.value, Severity.HIGH.value)
               for f in findings), _sinks(findings)


# Benign code for every rule above: none of it may be reported at all. Bounds
# the false-positive cost of the new sources, sinks and propagation forms.
_BENIGN = [
    pytest.param("""
        import subprocess as sp
        def go(unit_name):
            sp.run(["systemctl", "status", unit_name])
    """, id="alias-untainted-args"),
    pytest.param("""
        from mylib import run, system
        def go(command):
            run(command)
            system(command)
    """, id="same-names-from-unrelated-module"),
    pytest.param("""
        from .subprocess import run
        def go(command):
            run(command)
    """, id="relative-import-not-resolved"),
    pytest.param("""
        import os
        def go(payload):
            c = "ls "
            c += "-l"
            os.system(c)
    """, id="augassign-constant"),
    pytest.param("""
        import os
        def go(payload):
            for c in ("uptime", "df"):
                os.system(c)
    """, id="for-over-constants"),
    pytest.param("""
        import os
        def go(payload):
            [os.system(c) for c in ("uptime", "df")]
    """, id="comprehension-over-constants"),
    pytest.param("""
        import os
        def go(payload):
            sizes = [len(c) for c in payload["cmds"]]
            c = "uptime"
            os.system(c)
    """, id="comprehension-target-does-not-leak"),
    pytest.param("""
        import os
        def go(payload):
            if (c := "uptime"):
                os.system(c)
    """, id="walrus-constant"),
    pytest.param("""
        import os
        def go(registry):
            os.system(registry.pop("cmd"))
    """, id="pop-on-non-container"),
    pytest.param("""
        import subprocess, asyncio, yaml
        async def go(body):
            subprocess.getoutput("uptime")
            await asyncio.create_subprocess_exec("ls", "-l")
            yaml.safe_load(body)
    """, id="new-sinks-constant-or-safe"),
    pytest.param("""
        import subprocess
        def go(x):
            subprocess.run(["ls"], shell=False)
            subprocess.run(["ls"], shell=0)
            subprocess.run(["ls"], shell=None)
            subprocess.run(["ls"], shell="")
    """, id="shell-falsy-constants"),
    pytest.param("""
        def go(template):
            template.compile()
            template.execute()
    """, id="receiver-taint-limited-to-path-methods"),
    pytest.param("""
        import yaml
        def go(body):
            return list(yaml.load_all(body, Loader=yaml.SafeLoader))
    """, id="yaml-load-all-safe-loader"),
]


@pytest.mark.parametrize("code", _BENIGN)
def test_benign_code_for_new_rules_is_not_reported(tmp_path, code):
    p = _write(tmp_path, "b.py", code)
    findings, _ = scan_file(p)
    assert findings == [], _sinks(findings)


@pytest.mark.parametrize("code", [
    'pathlib.Path(payload["path"]).open()',
    'pathlib.Path(payload["path"]).open("r")',
    'pathlib.Path(payload["path"]).open("rb")',
    'open(payload["path"], "r")',
    'open(payload["path"], "rb")',
])
def test_read_mode_opens_stay_medium(tmp_path, code):
    p = _write(tmp_path, "r.py", f"""
        import pathlib
        def go(payload):
            {code}
    """)
    findings, _ = scan_file(p)
    assert [f.severity for f in findings if f.sink == "open"] == [Severity.MEDIUM.value]


def test_imported_module_open_keeps_function_form_mode_position(tmp_path):
    # io.open(path, "r") is function form: the mode is the SECOND argument.
    p = _write(tmp_path, "i.py", """
        import io
        def go(path):
            io.open(path, "r")
            io.open(path, "w")
    """)
    findings, _ = scan_file(p)
    assert [(f.severity, f.line) for f in findings if f.sink == "open"] == [
        (Severity.MEDIUM.value, 4), (Severity.HIGH.value, 5)]


def test_shell_one_is_critical_with_shell_note(tmp_path):
    p = _write(tmp_path, "s.py", """
        from subprocess import run
        def go(x):
            run("uptime", shell=1)
    """)
    findings, _ = scan_file(p)
    assert _sinks(findings) == [(Severity.CRITICAL.value, "subprocess.run", 4)]
    assert findings[0].note == "subprocess with shell=True"


def test_alias_resolution_keeps_yaml_safe_loader_exemption(tmp_path):
    p = _write(tmp_path, "y.py", """
        import yaml as y
        def safe(body):
            return y.load(body, Loader=y.SafeLoader)
        def unsafe(body):
            return y.load(body, Loader=y.Loader)
    """)
    findings, _ = scan_file(p)
    assert _sinks(findings) == [(Severity.CRITICAL.value, "yaml.load", 6)]


@pytest.mark.parametrize("mode", ["x", "r+", "rb+"])
def test_write_capable_open_modes_stay_high(tmp_path, mode):
    p = _write(tmp_path, "o.py", f"""
        def go(payload):
            open(payload["path"], "{mode}").write("a")
    """)
    findings, _ = scan_file(p)
    assert [f.severity for f in findings if f.sink == "open"] == [Severity.HIGH.value]


@pytest.mark.parametrize("code", [
    'zipfile.ZipFile("a.zip", "a").open(payload["name"], "w")',
    'fs.open(payload["path"], "wb")',
    'self.storage.open(payload["path"], "w")',
])
def test_method_open_with_mode_second_stays_high(tmp_path, code):
    # Review regression (wave4): ZipFile/fsspec-style .open(name, mode) puts the
    # mode SECOND; it must stay HIGH as it was before the Path.open change.
    p = _write(tmp_path, "m.py", f"""
        import zipfile
        def go(self, fs, payload):
            {code}
    """)
    findings, _ = scan_file(p)
    assert [f.severity for f in findings if f.sink == "open"] == [Severity.HIGH.value]


@pytest.mark.parametrize("call, severity", [
    ('fs.open(payload["path"], mode)', Severity.HIGH),
    ('self.fs.open(payload["path"], mode)', Severity.HIGH),
    ('fs.open(payload["path"], MODE)', Severity.HIGH),
    ('fs.open(payload["path"], "w" + suffix)', Severity.HIGH),
    ('fs.open(payload["path"], f"w{suffix}")', Severity.HIGH),
    ('fs.open(payload["path"], "a" if suffix else "w")', Severity.HIGH),
    ('fs.open(payload["path"], fs.O_WRONLY | fs.O_TRUNC, 0o600)', Severity.HIGH),
    ('fs.open(payload["path"], "r")', Severity.MEDIUM),
    ('fs.open(payload["path"])', Severity.MEDIUM),
], ids=["variable", "attribute-receiver", "constant-name", "computed", "f-string",
        "conditional", "flags", "literal-read", "no-mode"])
def test_method_open_severity_by_second_argument(tmp_path, call, severity):
    # Council w88-1: a second argument that is not a literal is HIGH, as in the
    # function form; a literal read mode or no mode stays MEDIUM.
    p = _write(tmp_path, "m.py", f"""
        MODE = "wb"
        def go(self, fs, payload, mode, suffix):
            {call}
    """)
    findings, _ = scan_file(p)
    assert _sinks(findings) == [(severity.value, "open", 4)]


def test_method_open_in_a_helper_is_reported_at_the_caller(tmp_path):
    _write(tmp_path, "m.py", """
        def save(path, mode):
            fs.open(path, mode)
        def handler(payload):
            save(payload["path"], "w")
    """)
    assert sorted(_sinks(scan_repo(str(tmp_path))), key=lambda s: s[2]) == [
        (Severity.HIGH.value, "open", 3), (Severity.HIGH.value, "-> save()", 5)]


@pytest.mark.parametrize("name", ["latest_release.py", "attest_signing.py", "contest_rules.py"])
# F-127 regression (fixed by this PR, fix/f127-scanner-coverage-closure): this was
# xfail(strict=True) while scan_repo(skip_tests=True) skipped any file whose name
# merely contained 'test_', so production modules like attest_signing.py were never
# scanned. It now passes and must keep passing.
def test_production_file_with_test_substring_is_scanned(tmp_path, name):
    _write(tmp_path, f"app/{name}", "import os\ndef r(command):\n    os.system(command)\n")
    # Assert the real sink finding, not just the file name: an INFO 'unparsed'
    # finding for the same file must not satisfy this regression.
    assert [(os.path.basename(f.file), f.sink, f.severity)
            for f in scan_repo(str(tmp_path))] == [(name, "os.system", Severity.CRITICAL.value)]


@pytest.mark.parametrize("rel", ["app/test_helpers.py", "app/tests/helpers_test.py",
                                 "tests/helpers_test.py"])
def test_test_files_are_still_skipped(tmp_path, rel):
    _write(tmp_path, rel, "import os\ndef r(command):\n    os.system(command)\n")
    assert scan_repo(str(tmp_path)) == []


@pytest.mark.parametrize("rel", ["helpers_test.py", "app/helpers_test.py", "app/tools/box_test.py"])
def test_suffix_named_file_outside_a_tests_folder_is_scanned(tmp_path, rel):
    # Council w88-1: production packages are always scanned.
    _write(tmp_path, rel, "import os\ndef r(command):\n    os.system(command)\n")
    assert [(os.path.relpath(f.file, str(tmp_path)).replace(os.sep, "/"), f.sink, f.severity)
            for f in scan_repo(str(tmp_path))] == [(rel, "os.system", Severity.CRITICAL.value)]


# F-110 regression (fixed by this PR, fix/f110-bom-and-incomplete-scan-exit): this
# was xfail(strict=True) while a UTF-8 BOM made scan_file return only INFO
# 'unparsed', so the sink in the file was never analysed. It now passes and must
# keep passing.
def test_bom_prefixed_file_is_still_analysed(tmp_path):
    p = _write(tmp_path, "bom.py", "import os\ndef r(command):\n    os.system(command)\n",
               encoding="utf-8-sig")
    findings, _ = scan_file(p)
    assert any(f.sink == "os.system" for f in findings)


# --------------------- label fixes (2026-12-08) and written-content deletes
# Source of the label fixes: R-trace-high-retriage-1207-r1. They change labels
# only. Before = behaviour at 999b809.
# Deletes of a file that holds written content are reported, as at 999b809
# (Council w82-1, 2026-12-22).


def test_label_renders_real_subscript_expression(tmp_path):
    # Before: plan['0'] (head name + stringified key). After: plan.steps[0].
    p = _write(tmp_path, "l.py", """
        import os
        def go(plan):
            step = plan.steps[0]
            os.system(step)
            os.system(plan.steps["k"])
    """)
    findings, _ = scan_file(p)
    assert [(f.line, f.tainted_by) for f in findings] == [
        (5, "plan.steps[0]"), (6, "plan.steps['k']")]


def test_label_renders_full_accessor_receiver(tmp_path):
    # Before: step.get('cmd') for step.args.get("cmd"). After: the real receiver.
    p = _write(tmp_path, "l.py", """
        import os
        def go(step):
            os.system(step.args.get("cmd"))
    """)
    findings, _ = scan_file(p)
    assert [f.tainted_by for f in findings] == ["step.args.get('cmd')"]


def test_written_content_label_does_not_repeat_the_path(tmp_path):
    # Before: '... -> path script_path -> path script_path -> this call'.
    p = _write(tmp_path, "w.py", """
        import subprocess
        def handler(payload):
            script_path = "/tmp/job.sh"
            with open(script_path, "w") as f:
                f.write(payload["body"])
            subprocess.run(["bash", script_path])
    """)
    findings, _ = scan_file(p)
    (hit,) = [f for f in findings if f.sink == "subprocess.run"]
    assert hit.tainted_by == ("written content from payload['body'] via f.write at line 6"
                              " -> path script_path -> this call")


def test_written_content_is_reported_at_a_delete_of_that_path(tmp_path):
    # A fixed path is reported too: a known over-report (see the module docstring).
    p = _write(tmp_path, "d.py", """
        import os, shutil
        def handler(payload):
            script_path = "/tmp/job.py"
            with open(script_path, "w") as f:
                f.write(payload["code"])
            os.remove(script_path)
            os.unlink(script_path)
            shutil.rmtree(script_path)
    """)
    findings, _ = scan_file(p)
    assert sorted(_sinks(findings), key=lambda s: s[2]) == [
        (Severity.HIGH.value, "os.remove", 7),
        (Severity.HIGH.value, "unlink", 8),
        (Severity.HIGH.value, "shutil.rmtree", 9),
    ]
    assert {f.tainted_by for f in findings} == {
        "written content from payload['code'] via f.write at line 6"
        " -> path script_path -> this call"}


@pytest.mark.parametrize("source, expected", [
    ("""
        import os
        def save(name, payload):
            with open(name, "w") as f:
                f.write(payload["content"])
            os.remove(name)
        def handler(payload):
            save(payload["name"], payload)
    """, [("os.remove", 6), ("-> save()", 8)]),
    ("""
        import os
        def handler(payload):
            match payload:
                case {"path": p}:
                    with open(p, "w") as f:
                        f.write(payload["content"])
                    os.remove(p)
    """, [("os.remove", 8)]),
    ("""
        import os
        def handler(payload):
            p = "first.tmp"
            for item in payload["items"]:
                with open(p, "w") as f:
                    f.write(payload["content"])
                os.remove(p)
                p = item
    """, [("os.remove", 8)]),
    ("""
        import os
        class Job:
            def set(self, payload):
                self.name = payload["path"]
            def go(self, payload):
                name = self.name
                with open(name, "w") as f:
                    f.write(payload["content"])
                os.remove(name)
    """, [("os.remove", 10)]),
    ("""
        import os
        def handler(payload):
            with resolve(payload["path"]) as d:
                with open(d, "w") as f:
                    f.write(payload["content"])
                os.remove(d)
    """, [("os.remove", 7)]),
], ids=["helper", "match", "loop", "attribute", "with"])
def test_delete_of_a_written_file_is_reported(tmp_path, source, expected):
    _write(tmp_path, "w.py", source)
    findings = scan_repo(str(tmp_path))
    assert sorted(((f.severity, f.sink, f.line) for f in findings), key=lambda s: s[2]) == [
        (Severity.HIGH.value, sink, line) for sink, line in expected]


def test_delete_sinks_still_flag_tainted_paths_and_content_still_flags_execution(tmp_path):
    # Tainted paths and other uses of the written file are reported too.
    p = _write(tmp_path, "d.py", """
        import os, shutil, pathlib, subprocess, sys
        def handler(payload):
            script_path = "/tmp/job.py"
            with open(script_path, "w") as f:
                f.write(payload["code"])
            os.remove(payload["p"])
            os.unlink(script_path + payload["suffix"])
            shutil.rmtree(payload["dir"])
            pathlib.Path(payload["p"]).unlink()
            os.chmod(script_path, 0o755)
            shutil.move(script_path, "/etc/cron.d/job")
            subprocess.run([sys.executable, script_path])
    """)
    findings, _ = scan_file(p)
    assert sorted(_sinks(findings), key=lambda s: s[2]) == [
        (Severity.HIGH.value, "os.remove", 7),
        (Severity.HIGH.value, "unlink", 8),
        (Severity.HIGH.value, "shutil.rmtree", 9),
        (Severity.HIGH.value, "unlink", 10),
        (Severity.HIGH.value, "os.chmod", 11),
        (Severity.HIGH.value, "shutil.move", 12),
        (Severity.HIGH.value, "subprocess.run", 13),
    ]


@pytest.mark.parametrize("delete_call, sink", [
    ('os.remove(open(f).read())', "os.remove"),
    ('shutil.rmtree(os.path.join("/srv", open(f).read().strip()))', "shutil.rmtree"),
], ids=["remove-of-read-content", "rmtree-of-joined-content"])
def test_delete_target_derived_from_written_content_is_still_flagged(tmp_path, delete_call, sink):
    # Review R-scanfp probes: a target computed from the written content is
    # HIGH (as at 999b809).
    p = _write(tmp_path, "c.py", f"""
        import os, shutil
        def handler(payload):
            f = "/tmp/x"
            with open(f, "w") as h:
                h.write(payload["c"])
            {delete_call}
    """)
    findings, _ = scan_file(p)
    hits = [x for x in findings if x.sink == sink]
    assert [(x.severity, x.line) for x in hits] == [(Severity.HIGH.value, 7)]
    assert "written content from payload['c']" in hits[0].tainted_by


# ------------------------------- read-back of tainted written content (scan18)

_RB_PREFIX = """
    import os, shutil, subprocess, pathlib, yaml
    from pathlib import Path
    def handler(payload):
        f = "/tmp/x"
        with open(f, "w") as h:
            h.write(payload["c"])
"""


@pytest.mark.parametrize("body, sink, severity", [
    ('p = open(f).read()\n    os.remove(p)', "os.remove", Severity.HIGH),
    ('Path(open(f).read()).unlink()', "unlink", Severity.HIGH),
    ('a = open(f).read()\n    b = a.strip()\n    c = b\n    shutil.rmtree(c)',
     "shutil.rmtree", Severity.HIGH),
    ('t = Path(f).read_text()\n    pathlib.Path(t).unlink()', "unlink", Severity.HIGH),
    ('with open(f) as r:\n        line = r.readline()\n    os.remove(line)',
     "os.remove", Severity.HIGH),
    ('eval(pathlib.Path(f).read_bytes())', "eval", Severity.CRITICAL),
    ('cmd_text = open(f, "r").read()\n    subprocess.run(cmd_text, shell=True)',
     "subprocess.run", Severity.CRITICAL),
    ('yaml.load(Path(f).read_text())', "yaml.load", Severity.CRITICAL),
], ids=["assign-remove", "path-unlink", "chain-rmtree", "read_text-unlink",
        "handle-readline", "read_bytes-eval", "read-shell", "read_text-yaml"])
def test_value_read_back_from_tainted_file_is_tainted(tmp_path, body, sink, severity):
    p = _write(tmp_path, "rb.py", textwrap.dedent(_RB_PREFIX) + "    " + body + "\n")
    findings, _ = scan_file(p)
    hits = [x for x in findings if x.sink == sink]
    assert [x.severity for x in hits] == [severity.value]
    assert "read-back of written content from payload['c']" in hits[0].tainted_by


@pytest.mark.parametrize("body", [
    'p = open(f).read()\n    os.remove(p)',
    'Path(open(f).read()).unlink()',
    'shutil.rmtree(Path(f).read_text())',
], ids=["assign-remove", "path-unlink", "read_text-rmtree"])
def test_read_back_of_untainted_content_is_not_tainted(tmp_path, body):
    p = _write(tmp_path, "rb.py", textwrap.dedent(_RB_PREFIX).replace('payload["c"]', '"constant"')
               + "    " + body + "\n")
    findings, _ = scan_file(p)
    assert findings == []


def test_read_back_of_unwritten_path_adds_no_finding(tmp_path):
    p = _write(tmp_path, "rb.py", """
        import os
        from pathlib import Path
        def handler(payload):
            with open("/tmp/x", "w") as h:
                h.write(payload["c"])
            p = open("/etc/other").read()
            os.remove(p)
            Path(Path("/etc/other2").read_text()).unlink()
            with open("/etc/other3") as r:
                os.remove(r.read())
    """)
    findings, _ = scan_file(p)
    assert findings == []
