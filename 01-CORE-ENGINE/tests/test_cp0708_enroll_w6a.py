"""COUNCIL-fix1215-w6a K1 (owner Decision 68): hermetic regressions for jarvis-safety-enroll and
jarvis-safety-maintenance. The Linux-only legs are in tests/test_cp0708_enroll_w6a_linux.py."""

import json
import subprocess
import sys
import types

import pytest

from tests.test_cp0708_enroll import CUSTODY, ENROLL, MAINTENANCE, Host, load_enroll


@pytest.fixture
def host(tmp_path, monkeypatch, capsys):
    instance = Host(tmp_path, monkeypatch, capsys)
    yield instance
    instance.close_leaks()


# --------------------------------------------------------------------------- item 7: JV-SEC-700


@pytest.mark.parametrize("path", [ENROLL, MAINTENANCE], ids=["enroll", "maintenance"])
def test_sec700_shebang_is_isolated_and_no_site(path):
    first = path.read_bytes().split(b"\n", 1)[0]
    assert first == b"#!/usr/bin/python3 -IS"


@pytest.mark.parametrize("isolated,no_site", [(1, 0), (0, 1), (0, 0)])
def test_sec700_enroll_refuses_without_isolation_and_no_site(monkeypatch, isolated, no_site):
    E = load_enroll()
    fake = types.SimpleNamespace(flags=types.SimpleNamespace(isolated=isolated, no_site=no_site),
                                 executable=sys.executable, platform=sys.platform)
    monkeypatch.setattr(E, "sys", fake)
    with pytest.raises(E.Refused, match=r"must run as /usr/bin/python3 -IS"):
        E._check_load_paths()


def test_sec700_enroll_flag_check_passes_with_both_flags(monkeypatch):
    """With isolation and no_site the flag check passes and the path checks run next."""
    E = load_enroll()
    fake = types.SimpleNamespace(flags=types.SimpleNamespace(isolated=1, no_site=1),
                                 executable=sys.executable, platform=sys.platform)
    monkeypatch.setattr(E, "sys", fake)
    seen = []

    def protected(info, path, **kwargs):
        seen.append(path)
        raise E.Refused("path check reached")

    monkeypatch.setattr(E, "_require_protected", protected)
    with pytest.raises(E.Refused, match="path check reached"):
        E._check_load_paths()
    assert seen


def _run_helper_main(*flags):
    return subprocess.run([sys.executable, *flags, str(MAINTENANCE), "prepublication", "/x", "1", "2"],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


def test_sec700_maintenance_main_refuses_without_no_site():
    done = _run_helper_main("-I")
    assert done.returncode != 0
    assert "must run as /usr/bin/python3 -IS" in done.stderr, done.stderr


def test_sec700_maintenance_main_with_both_flags_passes_the_flag_check():
    done = _run_helper_main("-I", "-S")
    assert "must run as /usr/bin/python3 -IS" not in done.stderr, done.stderr


# --------------------------------------------------------------------------- item 9: JV-MNT-700


def _partial(err):
    lines = [ln for ln in err.splitlines() if ln.startswith("{") and '"jarvis-safety-enroll partial"' in ln]
    assert len(lines) == 1, err
    return json.loads(lines[0])


def test_mnt700_stop_after_active_emits_one_partial_evidence_record(host, monkeypatch):
    prep = host.prepared()
    real = host.E._verify_children

    def stop_after_active(ctx):
        raise host.E.Stop("post-commit live verification failed: injected")

    monkeypatch.setattr(host.E, "_verify_children", stop_after_active)
    code, out, err = host.commit(prep)
    assert code == 4 and out == "STOP: post-commit live verification failed: injected\n", out
    record = _partial(err)
    assert record["outcome"] == "STOP: post-commit live verification failed: injected"
    assert record["exit_code"] == 4 and record["command"] == "commit"
    assert record["entry_state"] == "S0"
    steps = [s["step"] for s in record["steps"]]
    assert steps[:4] == ["8 intent", "9 create db", "10 p1", "11 witness"] and "12 active" in steps
    assert "12 active" in record["children"]
    assert record["installation_id"] == prep["installation_id"]
    assert real is not None


def test_mnt700_refusal_before_context_creation_emits_a_partial_record(host, monkeypatch):
    def refuse():
        raise host.E.Refused("helper bytes differ from the reviewed SHA-256: injected")

    monkeypatch.setattr(host.E, "_load_helper", refuse)
    code, out, err = host.prepare()
    assert code == 1 and out == "REFUSED: helper bytes differ from the reviewed SHA-256: injected\n", out
    record = _partial(err)
    assert record["exit_code"] == 1 and record["command"] == "prepare"
    assert record["context"] is False and record["steps"] == [] and record["children"] == {}


def test_mnt700_unexpected_failure_keeps_its_stop_line_and_emits_a_partial_record(host, monkeypatch):
    def boom(ctx):
        raise KeyError("injected")

    monkeypatch.setattr(host.E, "cmd_prepare", boom)
    code, out, err = host.prepare()
    assert code == 4 and out == "STOP: unexpected failure: KeyError: 'injected'\n", out
    assert _partial(err)["context"] is True


def test_mnt700_usage_error_still_emits_a_partial_record(host):
    code, out, err = host.run("bogus")
    assert code == 2 and out.startswith("USAGE: "), out
    assert _partial(err)["exit_code"] == 2


# --------------------------------------------------------------------------- item 10: JV-MNT-701


def _sha(raw):
    import hashlib
    return hashlib.sha256(raw).hexdigest()


def test_mnt701_evidence_keeps_the_digest_of_the_loaded_helper_after_replacement(host, tmp_path,
                                                                                monkeypatch):
    E = host.E
    fake_cp0708 = tmp_path / "app" / "deploy" / "cp0708"
    fake_cp0708.mkdir(parents=True)
    helper = fake_cp0708 / "jarvis-safety-maintenance"
    script = fake_cp0708 / "jarvis-safety-enroll"
    loaded = MAINTENANCE.read_bytes().replace(b"\r\n", b"\n")
    helper.write_bytes(loaded)
    script.write_bytes(b"# the installed enrollment file as observed\n")
    for name in ("_check_load_paths", "_require_protected"):
        monkeypatch.setattr(E, name, lambda *a, **k: None)
    monkeypatch.setattr(E, "_cp0708", lambda: fake_cp0708)
    monkeypatch.setattr(E, "__file__", str(script))
    monkeypatch.setattr(E, "_exec_helper", lambda data, path: host.H)
    monkeypatch.setattr(E, "_load_helper", host.original["_load_helper"])
    prep = host.prepared()
    real_final = E._final_inventory

    def replace_then_final(ctx):
        # replace both loader inputs AFTER this run read and compiled them
        helper.write_bytes(loaded + b"# replaced after load\n")
        script.write_bytes(b"# replaced after load\n")
        return real_final(ctx)

    monkeypatch.setattr(E, "_final_inventory", replace_then_final)
    code, out, err = host.commit(prep)
    assert code == 0, out + err
    evidence = json.loads(out.strip().splitlines()[-2])
    assert evidence["sources_sha256"]["jarvis-safety-maintenance"] == _sha(loaded)
    assert evidence["sources_sha256"]["jarvis-safety-enroll"] == _sha(b"# the installed enrollment file as observed\n")
    basis = evidence["sources_sha256_basis"]
    assert basis["jarvis-safety-maintenance"].startswith("loaded bytes")
    assert basis["jarvis-safety-enroll"].startswith("observation of the installed file")


def test_mnt701_kernel_digests_come_from_the_trusted_loader_not_the_path(host, monkeypatch):
    prep = host.prepared()
    loaded = {"core/safety.py": "1" * 64, "core/safety_binding.py": "2" * 64}
    monkeypatch.setitem(host.H, "LOADED_SOURCE_SHA256", loaded)
    code, out, err = host.commit(prep)
    assert code == 0, out + err
    evidence = json.loads(out.strip().splitlines()[-2])
    for name, digest in loaded.items():
        assert evidence["sources_sha256"][name] == digest           # not the file on disk now
        assert evidence["sources_sha256_basis"][name].startswith("loaded bytes compiled by the helper")


def test_mnt701_helper_loader_hashes_the_bytes_it_compiles():
    text = MAINTENANCE.read_text(encoding="utf-8")
    body = text[text.index("def _load_installed_core():"):text.index('if __name__ == "__main__"')]
    assert "raw = handle.read()" in body
    assert 'code = compile(raw, str(path), "exec")' in body
    assert 'LOADED_SOURCE_SHA256[f"core/{name}.py"] = hashlib.sha256(raw).hexdigest()' in body
    assert "LOADED_SOURCE_SHA256 = {}" in text.split("def _load_installed_core():")[0]


# --------------------------------------------------------------------------- item 11: JV-GOV-700

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


@pytest.mark.parametrize("kwargs,why", [
    ({"custody_sha256": "0" * 64}, "--custody-sha256 is degenerate"),
    ({"custody_sha256": "a" * 64}, "--custody-sha256 is degenerate"),
    ({"custodian_confirmation_sha256": "f" * 64}, "--custodian-confirmation-sha256 is degenerate"),
    ({"custody_sha256": EMPTY_SHA256}, "--custody-sha256 is degenerate"),
    ({"custodian_confirmation_sha256": EMPTY_SHA256}, "--custodian-confirmation-sha256 is degenerate"),
    ({"custodian_confirmation_sha256": CUSTODY}, "equals --custody-sha256"),
], ids=["custody-zeros", "custody-repeated-a", "confirmation-repeated-f", "custody-empty-digest",
        "confirmation-empty-digest", "custody-equals-confirmation"])
def test_gov700_degenerate_custody_values_are_refused(host, kwargs, why):
    prep = host.prepared()
    before = host.snapshot()
    code, out, _ = host.commit(prep, **kwargs)
    assert code == 1 and out.startswith("REFUSED: ") and why in out, out
    assert host.snapshot() == before and not (host.anchor / "INSTALLED").exists()


def test_gov700_valid_distinct_digests_are_accepted_and_still_labelled_attested(host):
    prep = host.prepared()
    code, out, _ = host.commit(prep)
    assert code == 0, out
    line = out.strip().splitlines()[-2]
    assert '"acknowledgement":"operator-attested"' in line and '"custody":"attested-not-verified"' in line


@pytest.mark.xfail(strict=True, reason="JV-GOV-700")
def test_gov700_legacy_repeated_character_custody_was_accepted(host):
    """The legacy acceptance (the old test default "a" * 64 / "b" * 64), isolated."""
    prep = host.prepared()
    code, out, _ = host.commit(prep, custody_sha256="a" * 64, custodian_confirmation_sha256="b" * 64)
    assert code == 0, out


# --------------------------------------------------------------------------- item 12: JV-REL-701


def _late(host, monkeypatch, change):
    real = host.E._verify_children

    def verify_then_change(ctx):
        real(ctx)
        change()

    monkeypatch.setattr(host.E, "_verify_children", verify_then_change)


@pytest.mark.parametrize("where", ["data", "state"])
def test_rel701_legacy_artifact_appearing_during_the_run_is_stop(host, monkeypatch, where):
    prep = host.prepared()
    directory = host.data if where == "data" else host.state
    _late(host, monkeypatch, lambda: (directory / "jarvis_safety.db-wal").write_bytes(b""))
    code, out, _ = host.commit(prep)
    assert code == 4 and out.startswith("STOP: ") and "default-name safety artifact present" in out, out


def test_rel701_env_file_that_becomes_invalid_is_stop(host, monkeypatch):
    prep = host.prepared()
    host.env = b"JARVIS_DATA=/srv/jarvis/data\n"

    def corrupt():
        host.env = b"JARVIS_DATA=/tmp/elsewhere\n"

    _late(host, monkeypatch, corrupt)
    code, out, _ = host.commit(prep)
    assert code == 4 and out.startswith("STOP: ") and "JARVIS_DATA/JARVIS_STATE must be absent" in out, out


def test_rel701_unchanged_installation_still_enrolls(host):
    host.env = b"JARVIS_DATA=/srv/jarvis/data\nJARVIS_STATE=/srv/jarvis/state\n"
    prep = host.prepared()
    code, out, _ = host.commit(prep)
    assert code == 0 and out.strip().splitlines()[-1].startswith("ENROLLED "), out


# --------------------------------------------------------------------------- item 13: JV-MNT-702


def test_mnt702_verify_with_an_active_daemon_is_refused_not_stop(host, monkeypatch):
    host.enrolled()
    seen = []

    def inventory(*args, **kwargs):
        seen.append(kwargs.get("activation_only"))
        return ["unit jarvis-platform.service: ActiveState=active"]

    monkeypatch.setattr(host.E, "_writer_inventory", inventory)
    detected = []
    real_detect = host.E._detect
    monkeypatch.setattr(host.E, "_detect", lambda ctx: detected.append(1) or real_detect(ctx))
    code, out, _ = host.verify()
    assert code == 1 and out.startswith("REFUSED: verify must run with the daemon stopped"), out
    assert seen == [True] and detected == []          # checked before the state read


def test_mnt702_unrelated_unsafe_offline_state_still_stops(host):
    host.enrolled()
    (host.store / "foreign-entry").write_bytes(b"x")
    code, out, _ = host.verify()
    assert code == 4 and out.startswith("STOP: unrecognized or unsafe state"), out


def test_mnt702_verify_of_a_stopped_enrolled_host_still_verifies(host):
    host.enrolled()
    code, out, _ = host.verify()
    assert code == 0 and out.strip().splitlines()[-1] == "VERIFIED", out


def test_mnt702_activation_only_inventory_skips_the_file_route_checks(tmp_path):
    """The verify-time inventory looks at processes and unit activity only (an installed
    interlock, by design present after Stage 9i, is not an activation finding)."""
    E = load_enroll()
    (tmp_path / "proc").mkdir()
    (tmp_path / "root" / "usr/local/libexec").mkdir(parents=True)
    (tmp_path / "root" / "usr/local/libexec/jarvis-death-check").write_bytes(b"")
    accounts = {"daemon_uid": 1000, "reader_uid": 1001, "store_gid": 1000, "reader_gid": 1001,
                "daemon_user": "jarvis-state", "reader_user": "jarvis"}

    def systemctl(args):
        if args[0] == "show":
            return 0, "LoadState=loaded\nActiveState=inactive\nUnitFileState=disabled\n"
        return 0, ""

    full = E._writer_inventory(tmp_path / "proc", systemctl, tmp_path / "root", accounts=accounts)
    assert any("jarvis-death-check" in f for f in full)
    assert E._writer_inventory(tmp_path / "proc", systemctl, tmp_path / "root", accounts=accounts,
                               activation_only=True) == []


# --------------------------------------------------------------------------- item 14: JV-MNT-703

ACCOUNTS = {"daemon_uid": 1000, "reader_uid": 1001, "store_gid": 1000, "reader_gid": 1001,
            "daemon_user": "jarvis-state", "reader_user": "jarvis"}


def _quiet_systemctl(args):
    if args[0] == "show":
        return 0, "LoadState=not-found\nActiveState=inactive\nUnitFileState=\n"
    return 0, ""


@pytest.mark.parametrize("base", ["run/systemd/system.control", "etc/systemd/system.control",
                                  "run/systemd/transient", "run/systemd/generator",
                                  "run/systemd/generator.early", "run/systemd/generator.late",
                                  "usr/lib/systemd/system", "lib/systemd/system",
                                  "etc/systemd/system.attached", "run/systemd/system.attached"])
def test_mnt703_interlock_dropin_in_any_systemd_load_location_is_a_b0_finding(tmp_path, base):
    E = load_enroll()
    (tmp_path / "proc").mkdir()
    dropin = tmp_path / "root" / base / "jarvis-platform.service.d" / "10-cp0708-interlock.conf"
    dropin.parent.mkdir(parents=True)
    dropin.write_bytes(b"[Service]\n")
    findings = E._writer_inventory(tmp_path / "proc", _quiet_systemctl, tmp_path / "root",
                                   accounts=ACCOUNTS)
    assert any("cp0708 interlock drop-in" in f and base in f.replace("\\", "/") for f in findings), findings


def test_mnt703_clean_fixture_has_no_finding(tmp_path):
    E = load_enroll()
    (tmp_path / "proc").mkdir()
    for base in E.UNIT_DIRS:
        (tmp_path / "root" / base / "jarvis-platform.service.d").mkdir(parents=True)
    assert E._writer_inventory(tmp_path / "proc", _quiet_systemctl, tmp_path / "root",
                               accounts=ACCOUNTS) == []
    for want in ("etc/systemd/system", "usr/local/lib/systemd/system", "run/systemd/system"):
        assert want in E.UNIT_DIRS          # the existing locations stay


# --------------------------------------------------------------------------- item 15: JV-ARCH-2352

REVIEWED_DROPIN = "/etc/systemd/system/jarvis-platform.service.d/10-cp0708-interlock.conf"


@pytest.mark.parametrize("paths,why", [
    ([REVIEWED_DROPIN, "/etc/systemd/system/jarvis-platform.service.d/20-x.conf"], "20-x.conf"),
    (["/run/systemd/system/jarvis-platform.service.d/10-cp0708-interlock.conf"], "/run/systemd/system"),
    (["/etc/systemd/system/service.d/10-cp0708-interlock.conf"], "/etc/systemd/system/service.d"),
], ids=["foreign-dropin", "same-name-foreign-path", "same-name-top-level-service.d"])
def test_arch2352_verify_refuses_a_foreign_platform_dropin(host, paths, why):
    host.enrolled()
    host.mp.setattr(host.E, "_platform_dropin_paths", lambda: list(paths))
    code, out, _ = host.verify()
    assert code == 1 and out.startswith("REFUSED: ") and "drop-in" in out and why in out, out


def test_arch2352_verify_fails_closed_when_the_dropin_inventory_is_unavailable(host):
    host.enrolled()

    def unavailable():
        raise OSError("systemctl show failed")

    host.mp.setattr(host.E, "_platform_dropin_paths", unavailable)
    code, out, _ = host.verify()
    assert code == 1 and "DropInPaths" in out and "unavailable" in out, out


@pytest.mark.parametrize("paths", [[REVIEWED_DROPIN], []], ids=["reviewed-alone", "none"])
def test_arch2352_reviewed_dropin_alone_passes_the_dropin_check(host, paths):
    host.enrolled()
    host.mp.setattr(host.E, "_platform_dropin_paths", lambda: list(paths))
    code, out, _ = host.verify()
    assert code == 0 and out.strip().splitlines()[-1] == "VERIFIED", out


def test_arch2352_dropin_paths_come_from_the_effective_manager_property(monkeypatch):
    E = load_enroll()
    calls = []

    def systemctl(args):
        calls.append(args)
        return 0, f"DropInPaths={REVIEWED_DROPIN} /etc/systemd/system/jarvis-platform.service.d/20-x.conf\n"

    monkeypatch.setattr(E, "_systemctl", systemctl)
    assert E._platform_dropin_paths() == [REVIEWED_DROPIN,
                                          "/etc/systemd/system/jarvis-platform.service.d/20-x.conf"]
    assert calls == [["show", "--property=DropInPaths", "--", "jarvis-platform.service"]]
    monkeypatch.setattr(E, "_systemctl", lambda args: (1, ""))
    with pytest.raises(OSError):
        E._platform_dropin_paths()
    monkeypatch.setattr(E, "_systemctl", lambda args: (0, "Something=else\n"))
    with pytest.raises(OSError):
        E._platform_dropin_paths()


# --------------------------------------------------------------------------- item 24: JV-SEC-308


def test_sec308_readme_calls_the_injection_checks_detection_after_process_startup():
    readme = " ".join((ENROLL.parent / "README.md").read_text(encoding="utf-8").split())
    part = readme.split("JV-SEC-308 (COUNCIL-fix1215-w6a item 24)", 1)[1][:700]
    for name in ("jarvis-death-check", "jarvis-restart-block-check", "INJECTION_PREFIXES", "LD_*",
                 "PYTHON*", "MALLOC_*", "INJECTION_NAMES"):
        assert name in part, name
    assert "is DETECTION AFTER PROCESS STARTUP" in part
    assert "cannot prevent what startup already did" in part
    # the README names the same checks the two helpers carry (the interlock files are unchanged)
    for helper in ("jarvis-death-check", "jarvis-restart-block-check"):
        text = (ENROLL.parent / helper).read_text(encoding="utf-8")
        assert 'INJECTION_PREFIXES = ("LD_", "PYTHON", "MALLOC_")' in text, helper
