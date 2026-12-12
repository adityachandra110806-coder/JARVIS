#!/usr/bin/python3 -I
# il_alertctx.py - COUNCIL-b6r1-interlock-v2-r2 Condition 1 Linux-root integration probe (diag clone only). Started by
# gd-alertctx.sh through systemd-run with the EXACT [Service] execution properties of the installed alert unit (read
# from `systemctl cat` of the literal instance). It loads the INSTALLED candidate /usr/local/libexec/jarvis-death-check
# as a module (no substitution of any kind) and, from inside that sandbox: (1) pins /etc/jarvis with the protected
# binding and verifies HALT and RESTART_BLOCK; (2) pins the root record directory (the helpers' pinned_records); (3) runs
# the REAL TRIP child exactly as trip_via_writer does (run_bounded, reader uid/gid, no groups, umask 077, TRIP_ENV, cwd
# /) and prints its raw result and the candidate's own parse; (4) reports this process's NoNewPrivs/Seccomp/CapEff and
# the mount IDs of the paths involved. One JSON line on stdout: B6R1-ALERTCTX {...}. LF, no BOM.
import json
import os
import sys
import types

CANDIDATE = "/usr/local/libexec/jarvis-death-check"
out = {"errors": []}


def status_fields():
    d = {}
    with open("/proc/self/status", encoding="ascii") as fh:
        for line in fh:
            k, _, v = line.partition(":")
            if k in ("NoNewPrivs", "Seccomp", "CapEff", "CapPrm", "CapAmb", "Uid", "Gid", "Groups"):
                d[k] = v.strip()
    return d


def mount_of(path):
    """(mount id, mount point) of the mount that contains path, from /proc/self/mountinfo (longest prefix)."""
    best = None
    with open("/proc/self/mountinfo", encoding="utf-8") as fh:
        for line in fh:
            f = line.split()
            mp = f[4]
            if path == mp or path.startswith(mp.rstrip("/") + "/") or mp == "/":
                if best is None or len(mp) >= len(best[1]):
                    best = (int(f[0]), mp)
    return best


try:
    out["self"] = status_fields()
    out["mounts"] = {p: mount_of(p) for p in ("/", "/etc/jarvis", "/var/lib/jarvis-interlock", "/var/lib/jarvis-clean-exit",
                                              "/usr/local/libexec", "/srv/jarvis/app")}
    with open(CANDIDATE, "rb") as fh:
        raw = fh.read()
    m = types.ModuleType("b6r1_alertctx_candidate")
    m.__file__ = CANDIDATE
    exec(compile(raw, CANDIDATE, "exec", dont_inherit=True), m.__dict__)
    b = m.binding
    try:
        with b.pin_directory(b.ANCHOR) as d:
            out["anchor_pin"] = {"ok": True, "mount": getattr(d, "mount", None),
                                 "HALT": b.verified_flag(d, "HALT"), "RESTART_BLOCK": b.verified_flag(d, "RESTART_BLOCK")}
    except Exception as exc:  # noqa: BLE001
        out["anchor_pin"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    current, policy, err = m.load_current()
    out["binding_error"] = err
    try:
        with m.pinned_records(policy) as d:
            out["record_pin"] = {"ok": True, "mount": getattr(d, "mount", None), "entries": m.directory_entries(d)}
    except Exception as exc:  # noqa: BLE001
        out["record_pin"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    reader = m.reader_identity(current)
    m.check_import_custody()
    req = json.dumps({"by": "jarvis-interlock", "reason": "b6r1 alert-context integration probe"}, sort_keys=True).encode("ascii")
    done = m.run_bounded([m.PYTHON, "-I", "-B", "-S", "-c", m.TRIP_CHILD], input=req, timeout=m.TRIP_TIMEOUT,
                         limit=m.TRIP_OUTPUT_LIMIT, user=reader.uid, group=reader.gid, extra_groups=[], umask=0o077,
                         env=dict(m.TRIP_ENV), cwd="/")
    out["trip_child_rc"] = done.returncode
    out["trip_child_raw"] = done.stdout.decode("ascii", "replace").strip()
    out["trip_child_stderr"] = done.stderr.decode("ascii", "replace")[:400]
    try:
        out["trip_child"] = json.loads(out["trip_child_raw"])
    except ValueError:
        out["trip_child"] = None
    out["trip_parse"] = list(m.parse_trip_result(done, reader))
    out["reader"] = [reader.uid, reader.gid, reader.name]
except Exception as exc:  # noqa: BLE001
    out["errors"].append(f"{type(exc).__name__}: {exc}")
print("B6R1-ALERTCTX " + json.dumps(out, sort_keys=True, default=str), flush=True)
sys.exit(0 if not out["errors"] else 1)
