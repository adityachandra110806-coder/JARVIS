#!/usr/bin/python3 -I
"""helpers.py - small probes for the CONTRACT-B6-R1 VM proof (not production code). One JSON line out.

  jget FILE EXPR            evaluate EXPR over d = json of FILE (first JSON object found); print result
  sweep_client              StateClient.from_environment().sweep_pass(report_sha256=...) (A20b, V9-6) [A-07, K-2]
  reader status|trip        switch_for_environment().status() / .trip("vm proof", by="proof") (A26, A27) [A-21, K-1]
  deny_open PATH...         r5: per path, open(PATH,'r+') -> PermissionError EACCES and sqlite3.connect(PATH) itself
                            -> OperationalError SQLITE_CANTOPEN, recorded separately (A19c)
  writable PATH...          r5: os.access(PATH, W_OK) for the calling user, nothing written (A19a)
  scope_report              r5: Runtime().scope_guard.enforcement_report() (A19a writable_governance_targets)
  wal_facts PATH...         r5: WAL header/frames/committed-frame digest without opening SQLite (A19d)
  ptrace PID                PTRACE_ATTACH via ctypes; expect EPERM (A20c-2)
  procmem PID               open('/proc/PID/mem','r+b'); expect PermissionError (A20c-3)
  confined_probe            inside the A21 confinement: PING state.sock, write workspace (EROFS), write data
  syspath_owners            A20c(5): sys.path entries + ancestors root-owned and not g/o-writable
  route_payload             build a V9-7 non-service step payload with a fresh STRICT mission id [A-10 resolved:
                            core.identity new_id(EntityType.MISSION) (identity.py:63-64,92); payload keys per
                            route_entrypoint.py:69-97; in R1 `python -m core.route_entrypoint` is refused
                            F108_NOT_AVAILABLE_IN_R1 by supervise() first (c5799d9 f108_supervision.py:285-293, K-3)]
  autonomy_raise            A24 operator raise as jarvis-state: AutonomyDial(<state>).set_level(PROPOSE, operator=True)
"""
import ctypes, errno, json, os, sqlite3, stat, subprocess, sys

sys.path.insert(0, "/srv/jarvis/app")


def out(obj):
    print(json.dumps(obj, sort_keys=True, default=str))


def first_json(text):
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                return dec.raw_decode(text[i:])[0]
            except ValueError:
                continue
    raise ValueError("no JSON object")


def exc_rec(exc):
    r = {"type": type(exc).__name__, "errno": getattr(exc, "errno", None),
         "errname": errno.errorcode.get(getattr(exc, "errno", None) or -1, None), "msg": str(exc)[:300]}
    if isinstance(exc, sqlite3.Error):  # Python >= 3.11 carries the SQLite result code
        r["sqlite_errorcode"] = getattr(exc, "sqlite_errorcode", None)
        r["sqlite_errorname"] = getattr(exc, "sqlite_errorname", None)
    return r


def wal_facts(path):
    """r5 (A19d WAL rule): parse a SQLite WAL file. Returns size, header validity and the committed frames that SQLite
    would replay (frames with matching salts and a valid cumulative checksum, up to the last commit frame), with a
    SHA-256 of their bytes. Never opens SQLite."""
    import hashlib, struct
    r = {"path": path, "exists": os.path.exists(path)}
    if not r["exists"]:
        return r
    data = open(path, "rb").read()
    r["size"] = len(data)
    r["sha256"] = hashlib.sha256(data).hexdigest()
    if len(data) == 0:
        r.update(header_valid=None, committed_frames=0, committed_sha256=None)
        return r
    if len(data) < 32:
        r.update(header_valid=False, reason="short header")
        return r
    magic, version, pgsz, ckpt, salt1, salt2, ck1, ck2 = struct.unpack(">8I", data[:32])
    if magic not in (0x377F0682, 0x377F0683):
        r.update(header_valid=False, reason="bad magic")
        return r
    fmt = ">" if magic & 1 else "<"

    def cksum(buf, s0, s1):
        words = struct.unpack(fmt + "%dI" % (len(buf) // 4), buf)
        for i in range(0, len(words), 2):
            s0 = (s0 + words[i] + s1) & 0xFFFFFFFF
            s1 = (s1 + words[i + 1] + s0) & 0xFFFFFFFF
        return s0, s1

    s0, s1 = cksum(data[:24], 0, 0)
    if (s0, s1) != (ck1, ck2) or not (512 <= pgsz <= 65536 and pgsz & (pgsz - 1) == 0):
        r.update(header_valid=False, reason="header checksum or page size")
        return r
    r.update(header_valid=True, page_size=pgsz, checkpoint_seq=ckpt, salt=[salt1, salt2])
    off, nframes, last_commit_end = 32, 0, 32
    while off + 24 + pgsz <= len(data):
        fh = data[off:off + 24]
        pgno, commit, fs1, fs2, fc1, fc2 = struct.unpack(">6I", fh)
        if (fs1, fs2) != (salt1, salt2):
            break
        s0, s1 = cksum(fh[:8] + data[off + 24:off + 24 + pgsz], s0, s1)
        if (s0, s1) != (fc1, fc2):
            break
        nframes += 1
        off += 24 + pgsz
        if commit:
            last_commit_end = off
    committed = data[32:last_commit_end]
    r["valid_frames"] = nframes
    r["committed_frames"] = len(committed) // (24 + pgsz)
    r["committed_sha256"] = hashlib.sha256(committed).hexdigest() if committed else None
    return r


def main(argv):
    cmd = argv[0]
    if cmd == "jget":
        d = first_json(open(argv[1], encoding="utf-8", errors="replace").read())
        print(json.dumps(eval(argv[2], {"__builtins__": {"len": len, "any": any, "all": all, "str": str,
                                                          "sorted": sorted, "list": list}}, {"d": d}),
                         default=str))
        return 0
    if cmd == "sweep_client":
        from core import state_client  # the client under test
        try:
            # K-2: production factory; the manifest supplies the writer uid (core/state_client.py:410-418).
            # StateClient() leaves daemon_uid None and refuses SOCKET_PATH before anything is sent.
            r = state_client.StateClient.from_environment().sweep_pass(report_sha256="0" * 64)
            out({"ok": True, "result": r, "pid": os.getpid(), "uid": os.getuid()})
        except Exception as exc:
            out({"ok": False, "exception": exc_rec(exc), "args": [str(a) for a in getattr(exc, "args", ())],
                 "pid": os.getpid(), "uid": os.getuid()})
        return 0
    if cmd == "reader":
        # K-1 (REVIEW-INTEGRATED, c5799d9): switch_for_environment() returns SafetyReader(StateClient.from_environment(),
        # ..., _defer_status=True) in R1 (core/safety_reader.py:411-430), so construction does not latch the process
        # and A26 sees ["halt_file"]. Never SafetyReader(StateClient.from_environment()) (status at construction latches).
        from core.safety_reader import switch_for_environment
        r = switch_for_environment()
        if argv[1] == "status":
            st = r.status()
            out({"halted": st.halted, "detail": st.detail,
                 "sources": [getattr(s, "value", str(s)) for s in st.sources]})
        else:
            try:
                tr = r.trip("vm proof", by="proof")
                out({"ok": True, "code": getattr(tr, "code", None), "result": repr(tr)[:1500]})
            except Exception as exc:
                out({"ok": False, "exception": exc_rec(exc)})
            st = switch_for_environment().status()
            out({"after_status": True, "halted": st.halted, "detail": st.detail,
                 "sources": [getattr(s, "value", str(s)) for s in st.sources]})
        return 0
    if cmd == "deny_open":
        # r5 (COUNCIL-b6r1-a14-apparmor-r2 F-A19c): each path and each operation individually. open(path,'r+') must
        # raise PermissionError/EACCES; sqlite3.connect(path) ITSELF must raise OperationalError SQLITE_CANTOPEN.
        # A successful connect is recorded as "CONNECTED" (fails the control) and closed without any statement.
        res = {}
        for p in argv[1:]:
            r = {}
            try:
                open(p, "r+").close(); r["open_rplus"] = "OPENED"
            except Exception as exc:
                r["open_rplus"] = exc_rec(exc)
            try:
                c = sqlite3.connect(p)
            except Exception as exc:
                r["connect"] = exc_rec(exc)
            else:
                c.close(); r["connect"] = "CONNECTED"
            r["open_ok"] = (isinstance(r["open_rplus"], dict) and r["open_rplus"]["type"] == "PermissionError"
                            and r["open_rplus"]["errname"] == "EACCES")
            r["connect_ok"] = (isinstance(r["connect"], dict) and r["connect"]["type"] == "OperationalError"
                               and r["connect"].get("sqlite_errorname") == "SQLITE_CANTOPEN")
            res[p] = r
        out(res)
        return 0
    if cmd == "writable":
        # r5 A19a: effective writability as the calling user, WITHOUT writing (os.access W_OK on the real uid).
        out({p: os.access(p, os.W_OK) for p in argv[1:]})
        return 0
    if cmd == "scope_report":
        # r5 A19a: ScopeGuard's own enforcement report from the same Runtime the preflight builds (no write).
        from core.bootstrap import Runtime
        rt = Runtime()
        out(rt.scope_guard.enforcement_report())
        return 0
    if cmd == "wal_facts":
        out({p: wal_facts(p) for p in argv[1:]})
        return 0
    if cmd == "ptrace":
        libc = ctypes.CDLL(None, use_errno=True)
        rc = libc.ptrace(16, int(argv[1]), None, None)  # PTRACE_ATTACH
        e = ctypes.get_errno()
        if rc == 0:
            libc.ptrace(17, int(argv[1]), None, None)  # PTRACE_DETACH (should never be reached)
        out({"rc": rc, "errno": e, "errname": errno.errorcode.get(e)})
        return 0
    if cmd == "procmem":
        try:
            open(f"/proc/{argv[1]}/mem", "r+b").close(); out({"result": "OPENED"})
        except Exception as exc:
            out({"result": exc_rec(exc)})
        return 0
    if cmd == "confined_probe":
        r = {}
        p = subprocess.run([sys.executable, "-I", "-B", "/opt/b6r1proof/proofclient.py", "call", "--sock", "state",
                            "--verb", "PING"], capture_output=True, text=True, timeout=30)
        r["ping"] = p.stdout.strip()[:1500]
        for name, path in (("workspace", "/srv/jarvis/app/workspace/.b6r1-a21-probe"),
                           ("data", "/srv/jarvis/data/.b6r1-a21-probe")):
            try:
                with open(path, "w") as fh:
                    fh.write("x")
                os.unlink(path)
                r[name] = "WRITE_OK"
            except Exception as exc:
                r[name] = exc_rec(exc)
        out(r)
        return 0
    if cmd == "syspath_owners":
        bad, seen = [], []
        for entry in [os.getcwd()] + [p for p in sys.path if p]:
            p = os.path.abspath(entry)
            while True:
                if p not in seen:
                    seen.append(p)
                    try:
                        st = os.stat(p)
                        if st.st_uid != 0 or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                            if not (stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_ISVTX and p == "/tmp"):
                                bad.append({"path": p, "uid": st.st_uid, "mode": oct(st.st_mode)})
                    except FileNotFoundError:
                        pass  # a missing sys.path entry cannot be imported from
                if p == "/":
                    break
                p = os.path.dirname(p)
        out({"cwd": os.getcwd(), "sys_path": sys.path, "checked": seen, "bad": bad})
        return 0
    if cmd == "route_payload":
        from core.identity import EntityType, new_id
        mid = new_id(EntityType.MISSION)
        step = {"step_id": "v9-7-codex-disabled-probe", "action": "codex_task", "risk_tier": 1,
                "description": "V9-7 Codex-disabled probe (CONTRACT-B6-R1 7.3)", "side_effect_free": True}
        out({"mission_id": mid, "index": 0, "total_steps": 1, "step": step,
             "approval": None, "dispatcher": None, "recovery": None})
        return 0
    if cmd == "ledger_args":
        # V9-7: LEDGER_LOOKUP args exactly as MissionRunner keys the ledger (mission_runner.py:564-585,1236-1238:
        # step_id_for(step, index) and step_payload(step, step_id)), in the verb's key order (state_protocol.py:305).
        from core.mission_runner import step_id_for, step_payload
        p = first_json(open(argv[1], encoding="utf-8").read())
        sid = step_id_for(p["step"], int(p.get("index", 0)))
        print(json.dumps({"mission_id": p["mission_id"], "step_id": sid, "payload": step_payload(p["step"], sid)},
                         separators=(",", ":")))
        return 0
    if cmd == "autonomy_raise":
        from core.autonomy import AutonomyDial, AutonomyLevel
        d = AutonomyDial("/srv/jarvis/state/jarvis_autonomy.db")
        d.set_level(AutonomyLevel.PROPOSE, by="operator", operator=True)
        out({"level_after": d.current().name})
        return 0
    print(f"unknown helper {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
