#!/usr/bin/python3 -I
# ilj.py - interlock v2 proof kit: journal capture parser and judge (COUNCIL-b6r1-interlock-v2-r1 Condition 6).
# Pure functions over `journalctl -o json` captures; stdlib only; run as root with /usr/bin/python3 -I -B.
# Evidence rules (Condition 6): trusted journal fields only (_PID, _UID, _SYSTEMD_UNIT, _SYSTEMD_INVOCATION_ID,
# _BOOT_ID, _CMDLINE set by journald; UNIT/INVOCATION_ID/MESSAGE_ID/COMMAND/EXIT_*/JOB_*/UNIT_RESULT only from
# _PID=1 _UID=0 entries, i.e. the manager). Never post-exit ExecMainPID/InvocationID, never timestamp-only windows,
# never a failed query: a capture is valid only if it is well-formed AND holds the start and end window markers.
# Helper output formats: deploy/cp0708/jarvis-death-check (journal(), every run ends with exactly one
# JARVIS-INTERLOCK-TERMINAL line) and jarvis-restart-block-check. Written LF, no BOM.
# Every judge line: CHECK|<name>|PASS|FAIL|RECORDED|<evidence>; then INV|<invocation or None>.
import json
import re
import sys

# ---------------------------------------------------------------- systemd 255 message ids (sd-messages.h)
MID_STARTING = "7d4958e842da4a758f6c1cdc7b36dcc5"
MID_STARTED = "39f53479d3a045ac8e11786248231fbf"      # start job done (Type=simple: after the main fork)
MID_FAILED = "be02cf6855d2428ba40df7e9d022f03d"       # start job failed
MID_SUCCESS = "7ad2d189f7e94e70a38c781354912448"      # "Deactivated successfully."
MID_FAILURE_RESULT = "d9b373ed55a64feb8242e02dbe79a49c"  # "Failed with result '<UNIT_RESULT>'."
MID_PROCESS_EXIT = "98e322203f7a4ed290d09fe03c09fe15"  # failing process exit: COMMAND, EXIT_CODE, EXIT_STATUS

# ---------------------------------------------------------------- helper identities and lines (aligned to the code)
HELPER_RB = "/usr/local/libexec/jarvis-restart-block-check"
HELPER_DC = "/usr/local/libexec/jarvis-death-check"
IDENT_RB = "jarvis-restart-block-check"
IDENT_DC = "jarvis-death-check"
# r13 (COUNCIL-b6r1-interlock-v2-r2 Condition 4): the proof-only admission fixture (admission rows only)
HELPER_FIX = "/opt/b6r1proof/jarvis-death-check-admit-fixture"
IDENT_FIX = "jarvis-death-check-admit-fixture"
HALT_PRE_PREFIX = "/bin/sh -c if test -f /etc/jarvis/HALT"
H = r"[0-9a-f]{32}"
PATTERNS = {
    "halt_refusal": r"^JARVIS-HALT-REFUSAL: /etc/jarvis/HALT present$",
    "rb_refusal": r"^JARVIS-RESTART-BLOCK-REFUSAL: /etc/jarvis/RESTART_BLOCK present$",
    # r2 Condition 7: death-check flag refusals use this wording; the HALT/RESTART_BLOCK refusal lines stay exclusive
    # to the unit's HALT pre-command and the restart-block check
    "admission_flag": rf"^JARVIS-INTERLOCK-ADMISSION-FLAG phase=(initial|final) unit=(\S+) invocation=({H}) flag=(HALT|RESTART_BLOCK)$",
    "admitted": rf"^JARVIS-INTERLOCK-ADMITTED unit=(\S+) invocation=({H}) boot=",
    "start_refusal": rf"^JARVIS-INTERLOCK-REFUSAL unit=(\S+) invocation=({H}) class=(\S+)",
    "clean": rf"^JARVIS-INTERLOCK-CLEAN unit=(\S+) invocation=({H}) boot=",
    "refused_start": rf"^JARVIS-INTERLOCK-REFUSED-START unit=(\S+) invocation=({H}) flag=(HALT|RESTART_BLOCK)\b",
    "callback": rf"^JARVIS-INTERLOCK-CALLBACK unit=(\S+) invocation=({H}) class=(\S+)",
    "incident": rf"^JARVIS-INTERLOCK-INCIDENT id=({H}) class=(\S+)",
    "leg_halt": rf"^JARVIS-INTERLOCK-HALT (CONFIRMED|UNCONFIRMED) incident=({H})",
    "leg_rb": rf"^JARVIS-INTERLOCK-RESTART-BLOCK (CONFIRMED|UNCONFIRMED) incident=({H})",
    "leg_trip": rf"^JARVIS-INTERLOCK-TRIP (CONFIRMED|UNCONFIRMED|INDETERMINATE) incident=({H})",
    "leg_alert": rf"^JARVIS-INTERLOCK-ALERT (DELIVERED|UNDELIVERED|NO_TRANSPORT) incident=({H})",
    "handled": rf"^JARVIS-INTERLOCK-HANDLED incident=({H}) mode=(\S+) outcome=(COMPLETE|INCOMPLETE)",
    "terminal": r"^JARVIS-INTERLOCK-TERMINAL mode=(\S+) unit=(\S+) invocation=(\S+) class=(\S+) rc=(\d+)$",
    "check_error": r"^JARVIS-INTERLOCK-(CHECK-ERROR|PERSIST UNCONFIRMED|RESTORE UNCONFIRMED|HANDLER (UNAVAILABLE|FAILED))\b",
    "probe_main": r"^B6R1-PROBE-MAIN-EXEC\b",
    "writer_trip": r"^STATE-WRITER-TRIP peer_uid=(\d+) peer_pid=(\d+) code=(\S+) epoch=(\S+) correlation_id=([0-9a-f]{32}|-) reason_len=(\d+) reason_sha256=([0-9a-f]{64})$",
}
CORR_IN_LINE = r"\bcorrelation_id=([0-9a-f]{32})\b"
PEERPID_IN_LINE = r"\bpeer_pid=(\d+)\b"
PEERUID_IN_LINE = r"\bpeer_uid=\[(\d+), (\d+), (\d+)\]"
LEG_NAMES = ("incident", "leg_halt", "leg_rb", "leg_trip", "leg_alert", "handled")
ADMIT_PLAIN = ("ADMITTED", "REFUSED_HALT", "REFUSED_RESTART_BLOCK")
NOT_INCIDENT = ("ADMITTED", "REFUSED_HALT", "REFUSED_RESTART_BLOCK", "REFUSED_START", "CLEAN", "DUPLICATE",
                "CHECK_ERROR", "STATUS", "-")
WRITER_UNIT = "jarvis-state-writer.service"
MARK_TAG = "b6r1proof"
HEX32 = re.compile(rf"^{H}$")


def _val(v):
    """journalctl -o json: str, list of ints (binary), or list of values (repeated field: kept as a list)."""
    if isinstance(v, str):
        return v
    if isinstance(v, list) and v and all(isinstance(x, int) for x in v):
        return bytes(v).decode("utf-8", "replace")
    if isinstance(v, list):
        return [_val(x) for x in v]
    return None


def load(path):
    """Returns (entries, bad_line_numbers). Entries keep file (= journal) order."""
    entries, bad = [], []
    with open(path, "rb") as fh:
        for n, raw in enumerate(fh, 1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw.decode("utf-8"))
                if not isinstance(obj, dict):
                    raise ValueError("not an object")
            except Exception:  # noqa: BLE001
                bad.append(n)
                continue
            entries.append({k: _val(v) for k, v in obj.items()})
    return entries, bad


def s(e, k):
    v = e.get(k)
    return v if isinstance(v, str) else None


def is_manager(e):
    return s(e, "_PID") == "1" and s(e, "_UID") == "0"


def manager_for(entries, unit):
    return [e for e in entries if is_manager(e) and s(e, "UNIT") == unit]


def procs_for(entries, unit):
    return [e for e in entries if s(e, "_SYSTEMD_UNIT") == unit and s(e, "_PID") != "1"]


def classify_proc(e):
    """Which command of the unit produced the entry (SYSLOG_IDENTIFIER is the executor's stream identifier =
    basename of the command path; _CMDLINE, when journald could read it, must agree)."""
    ident, cmd = s(e, "SYSLOG_IDENTIFIER"), s(e, "_CMDLINE")
    if ident == "sh" and (cmd is None or cmd.startswith(HALT_PRE_PREFIX)):
        return "halt-pre"
    if ident == IDENT_RB and (cmd is None or HELPER_RB in cmd):
        return "rb-check"
    if ident == IDENT_FIX and (cmd is None or HELPER_FIX in cmd):
        return "death-start"
    if ident == IDENT_DC and (cmd is None or HELPER_DC in cmd):
        words = (cmd or "").split()
        msg = s(e, "MESSAGE") or ""
        mt = re.search(PATTERNS["terminal"], msg)
        if "--post-stop" in words or (mt and mt.group(1) == "post-stop"):
            return "death-post"
        if "--alert" in words or (mt and mt.group(1) == "alert"):
            return "death-alert"
        if "--replay" in words or (mt and mt.group(1) == "replay"):
            return "death-replay"
        return "death-start" if cmd is not None else "death-unknown"
    return "main"


def markers(entries):
    return [s(e, "MESSAGE") for e in entries if s(e, "SYSLOG_IDENTIFIER") == MARK_TAG]


def _m(name, msg):
    return msg is not None and re.search(PATTERNS[name], msg) is not None


def unit_view(entries, unit):
    mgr = manager_for(entries, unit)
    prc = procs_for(entries, unit)
    invs_m = sorted({s(e, "INVOCATION_ID") for e in mgr if s(e, "INVOCATION_ID")})
    invs_p = sorted({s(e, "_SYSTEMD_INVOCATION_ID") for e in prc if s(e, "_SYSTEMD_INVOCATION_ID")})
    return {"manager": mgr, "procs": prc, "invs_manager": invs_m, "invs_procs": invs_p}


def mgr_msgs(view, inv, mid):
    return [e for e in view["manager"] if s(e, "MESSAGE_ID") == mid and s(e, "INVOCATION_ID") == inv]


def proc_lines(view, inv):
    """(class, message, entry) of the invocation's processes. A death-check process whose _CMDLINE journald could
    not read (short-lived) takes the mode of its own JARVIS-INTERLOCK-TERMINAL line (same _PID, same invocation)."""
    rows = [(classify_proc(e), s(e, "MESSAGE"), e) for e in view["procs"] if s(e, "_SYSTEMD_INVOCATION_ID") == inv]
    mode = {}
    for c, m, e in rows:
        mm = re.search(PATTERNS["terminal"], m or "")
        if mm and s(e, "SYSLOG_IDENTIFIER") == IDENT_DC:
            mode[s(e, "_PID")] = {"admit": "death-start", "post-stop": "death-post", "alert": "death-alert",
                                  "replay": "death-replay"}.get(mm.group(1), "death-unknown")
    return [((mode.get(s(e, "_PID"), c) if c in ("death-unknown", "death-start") and s(e, "_CMDLINE") is None else c), m, e)
            for c, m, e in rows]


def terminals(lines, mode=None, inv=None):
    out = []
    for c, msg, _ in lines:
        mm = re.search(PATTERNS["terminal"], msg or "")
        if mm and (mode is None or mm.group(1) == mode) and (inv is None or mm.group(3) == inv):
            out.append({"mode": mm.group(1), "unit": mm.group(2), "invocation": mm.group(3), "class": mm.group(4),
                        "rc": mm.group(5), "proc_class": c})
    return out


def summarize(entries, unit, inv):
    v = unit_view(entries, unit)
    exits = [{"command": s(e, "COMMAND"), "exit_code": s(e, "EXIT_CODE"), "exit_status": s(e, "EXIT_STATUS")}
             for e in mgr_msgs(v, inv, MID_PROCESS_EXIT)]
    procs = {}
    for c, msg, e in proc_lines(v, inv):
        p = procs.setdefault(s(e, "_PID"), {"class": c, "ident": s(e, "SYSLOG_IDENTIFIER"), "cmdline": s(e, "_CMDLINE"),
                                            "transport": s(e, "_TRANSPORT"), "lines": []})
        p["lines"].append(msg)
    return {"unit": unit, "invocation": inv, "invs_manager": v["invs_manager"], "invs_procs": v["invs_procs"],
            "starting": len(mgr_msgs(v, inv, MID_STARTING)), "started": len(mgr_msgs(v, inv, MID_STARTED)),
            "job_failed": [s(e, "JOB_RESULT") for e in mgr_msgs(v, inv, MID_FAILED)],
            "success": len(mgr_msgs(v, inv, MID_SUCCESS)),
            "unit_results": [s(e, "UNIT_RESULT") for e in mgr_msgs(v, inv, MID_FAILURE_RESULT)],
            "exits": exits, "procs": procs}


def writer_trips(entries):
    out = []
    for e in procs_for(entries, WRITER_UNIT):
        msg = s(e, "MESSAGE")
        if msg is not None and msg.startswith("STATE-WRITER-TRIP "):
            mm = re.search(PATTERNS["writer_trip"], msg)
            out.append({"message": msg, "ok_format": bool(mm),
                        "peer_uid": mm.group(1) if mm else None, "peer_pid": mm.group(2) if mm else None,
                        "code": mm.group(3) if mm else None, "correlation_id": mm.group(5) if mm else None})
    return out


def legs(msgs):
    """Incident lines in journal order: [(name, status, incident id, message)]."""
    out = []
    for msg in msgs:
        for name in LEG_NAMES:
            mm = re.search(PATTERNS[name], msg or "")
            if mm:
                if name in ("incident", "handled"):
                    out.append((name, mm.group(2) if name == "incident" else mm.group(3), mm.group(1), msg))
                else:
                    out.append((name, mm.group(1), mm.group(2), msg))
    return out


class Judge:
    def __init__(self):
        self.rows = []

    def add(self, name, ok, ev):
        st = ok if isinstance(ok, str) else ("PASS" if ok else "FAIL")
        self.rows.append((name, st, " ".join(str(ev).split())[:700]))


def _term_check(j, name, got, want):
    """want: none | <CLASS> | incident | any. got: terminal records of one mode for the invocation."""
    if want == "none":
        j.add(name, got == [], f"terminal records {[(t['class'], t['rc']) for t in got]} (expect none)")
    elif want == "any":
        j.add(name, len(got) == 1, f"terminal records {[(t['class'], t['rc']) for t in got]} (expect exactly one)")
    elif want == "incident":
        j.add(name, len(got) == 1 and got[0]["class"] not in NOT_INCIDENT and got[0]["rc"] == "1",
              f"terminal records {[(t['class'], t['rc']) for t in got]} (expect exactly one incident class, rc=1)")
    else:
        j.add(name, len(got) == 1 and got[0]["class"] == want,
              f"terminal records {[(t['class'], t['rc']) for t in got]} (expect exactly one {want})")


def judge(entries, bad, a):
    j = Judge()
    j.add("capture-wellformed", not bad, f"{len(entries)} entries, malformed lines {bad[:5]}")
    mk = markers(entries)
    for which in ("mark_start", "mark_end"):
        want = a.get(which)
        if want:
            n = mk.count(want)
            j.add(f"capture-{which.replace('_', '-')}", n == 1, f"window marker {want} found {n}x (cursor-bounded capture)")
    if a.get("mark_start") and a.get("mark_end") and mk.count(a["mark_start"]) == 1 and mk.count(a["mark_end"]) == 1:
        j.add("capture-order", mk.index(a["mark_start"]) < mk.index(a["mark_end"]), "start marker precedes end marker")
    unit = a["unit"]
    v = unit_view(entries, unit)
    invs = sorted(set(v["invs_manager"]) | set(v["invs_procs"]))
    want_n = int(a.get("invocations", 1))
    j.add("invocations", len(invs) == want_n and set(v["invs_procs"]) <= set(v["invs_manager"]),
          f"{unit}: manager invocations {v['invs_manager']} process invocations {v['invs_procs']} (expect {want_n}, procs subset of manager)")
    inv = invs[0] if len(invs) == 1 and HEX32.match(invs[0] or "") else None
    if a.get("inv") and a["inv"] != "auto":
        j.add("invocation-match", inv == a["inv"], f"window invocation {inv} == expected {a['inv']}")
    summ = {"invocation": inv, "markers": mk}
    if inv is None:
        j.add("invocation-unique", False, "no single valid invocation: every correlated check fails closed")
        return j, summ
    summ.update(summarize(entries, unit, inv))
    if a.get("boot"):
        bids = sorted({s(e, "_BOOT_ID") for e in v["manager"] + v["procs"]
                       if s(e, "INVOCATION_ID") == inv or s(e, "_SYSTEMD_INVOCATION_ID") == inv})
        j.add("boot", bids == [a["boot"]], f"boot ids of the invocation's entries {bids} == [{a['boot']}]")
    # ---- manager ----
    sj = a.get("start_job")
    if sj == "failed":
        j.add("start-job", summ["started"] == 0 and summ["job_failed"] == ["failed"],
              f"start job: Started msgs {summ['started']}, failed msgs {summ['job_failed']} (expect one JOB_RESULT=failed, no Started)")
    elif sj == "done":
        j.add("start-job", summ["started"] == 1 and not summ["job_failed"],
              f"start job: Started msgs {summ['started']}, failed msgs {summ['job_failed']} (expect one Started)")
    ur = a.get("unit_result")
    if ur:
        got = summ["unit_results"]
        if ur == "any":
            j.add("unit-result", "RECORDED", f"failure-result messages {got}")
        elif ur == "none":
            j.add("unit-result", got == [], f"failure-result messages {got} (expect none)")
        else:
            j.add("unit-result", got == [ur], f"failure-result messages {got} (expect exactly ['{ur}'])")
    if a.get("deactivated"):
        j.add("deactivated", summ["success"] == int(a["deactivated"]), f"'Deactivated successfully' msgs {summ['success']} (expect {a['deactivated']})")
    pre = a.get("pre_exit")
    if pre:
        pe = [x for x in summ["exits"] if x["command"] == "ExecStartPre"]
        if pre == "none":
            j.add("pre-exit", pe == [], f"failing ExecStartPre exits {pe} (expect none)")
        else:
            j.add("pre-exit", pe == [{"command": "ExecStartPre", "exit_code": "exited", "exit_status": pre}],
                  f"failing ExecStartPre exits {pe} (expect exactly one exited/{pre})")
    me = a.get("main_exit")
    if me:
        mx = [x for x in summ["exits"] if x["command"] == "ExecStart"]
        if me == "none":
            j.add("main-exit", mx == [], f"failing ExecStart exits {mx} (expect none)")
        elif me == "any":
            j.add("main-exit", "RECORDED", f"failing ExecStart exits {mx}")
        else:
            code, _, st = me.partition(":")
            j.add("main-exit", mx == [{"command": "ExecStart", "exit_code": code, "exit_status": st}],
                  f"failing ExecStart exits {mx} (expect exactly one {code}/{st})")
    other = [x for x in summ["exits"] if x["command"] not in ("ExecStartPre", "ExecStart")]
    if a.get("no_other_exits"):
        j.add("no-other-failing-process", other == [], f"other failing control processes {other} (expect none)")
    elif other:
        j.add("other-failing-process", "RECORDED", f"{other}")
    # ---- processes ----
    lines = proc_lines(v, inv)
    cls_counts = {}
    for p in summ["procs"].values():
        cls_counts[p["class"]] = cls_counts.get(p["class"], 0) + 1
    j.add("process-classes", "RECORDED", f"{cls_counts}")
    ref = a.get("refusal")
    if ref:
        hl = [c for c, m, _ in lines if _m("halt_refusal", m)]
        rl = [c for c, m, _ in lines if _m("rb_refusal", m)]
        rb_any = [m for c, m, _ in lines if c == "rb-check"]
        if ref == "halt":       # the unit's own HALT line (status 3) wins; later pre-commands never run
            j.add("refusal-line", hl == ["halt-pre"], f"JARVIS-HALT-REFUSAL lines by source {hl} (expect exactly ['halt-pre'])")
            j.add("refusal-precedence", not rl and not rb_any, f"restart-block check lines {len(rb_any)} (expect 0: status 3 wins)")
        elif ref in ("halt-dc", "late-dc"):  # the death-check's own flag check refuses (initial, or final boundary)
            ph = "initial" if ref == "halt-dc" else "final"
            af = [(c, re.search(PATTERNS["admission_flag"], m).groups()) for c, m, _ in lines if _m("admission_flag", m)]
            ok = (len(af) == 1 and af[0][0] == "death-start" and af[0][1][0] == ph and af[0][1][2] == inv and af[0][1][3] == "HALT")
            j.add("refusal-line", ok, f"JARVIS-INTERLOCK-ADMISSION-FLAG lines {[(c, g[0], g[3]) for c, g in af]} (expect exactly one phase={ph} flag=HALT for {inv} from the admission pre-command)")
            j.add("refusal-lines-exclusive", not hl and not rl, f"HALT/RESTART_BLOCK refusal lines {hl + rl} (expect none: exclusive to the base HALT line and the restart-block check)")
        elif ref == "rb":
            j.add("refusal-line", rl == ["rb-check"], f"JARVIS-RESTART-BLOCK-REFUSAL lines by source {rl} (expect exactly ['rb-check'])")
            j.add("no-halt-refusal", not hl, f"JARVIS-HALT-REFUSAL lines {len(hl)} (expect 0)")
        elif ref == "none":
            j.add("no-refusal-lines", not hl and not rl, f"HALT refusal {hl}, restart-block refusal {rl} (expect none)")
    adm = a.get("admit")
    if adm:
        got = terminals(lines, "admit", inv)
        _term_check(j, "admission", got, adm)
        al = [m for c, m, _ in lines if _m("admitted", m)]
        if adm == "ADMITTED":
            j.add("admission-line", len(al) == 1, f"JARVIS-INTERLOCK-ADMITTED lines {len(al)} (expect 1)")
        else:
            j.add("no-admission-line", not al, f"JARVIS-INTERLOCK-ADMITTED lines {len(al)} (expect 0: no death-check admission)")
    ps = a.get("poststop")
    if ps:
        _term_check(j, "post-stop", terminals(lines, "post-stop", inv), ps)
        if ps == "CLEAN":
            cl = [m for c, m, _ in lines if _m("clean", m)]
            j.add("clean-receipt-line", len(cl) == 1, f"JARVIS-INTERLOCK-CLEAN lines {len(cl)} (expect 1)")
        if ps == "REFUSED_START":
            rs = [m for c, m, _ in lines if _m("refused_start", m)]
            j.add("refused-start-line", len(rs) == 1, f"JARVIS-INTERLOCK-REFUSED-START lines {len(rs)} (expect 1: journal record only)")
            pc = a.get("precommand")
            if pc:   # r2 Condition 7: attribution of the refusal to the expected precommand
                j.add("refused-start-precommand", len(rs) == 1 and f" precommand={pc} " in rs[0] + " ",
                      f"post-stop REFUSED-START attributes precommand={pc}: {rs[:1]}")
    mn = a.get("main")
    if mn:
        ml = [m for c, m, _ in lines if c == "main"]
        mx = [x for x in summ["exits"] if x["command"] == "ExecStart"]
        if mn == "no":
            j.add("no-main-execution", not ml and not mx and summ["started"] == 0,
                  f"main-process journal lines {len(ml)}, ExecStart exits {len(mx)}, Started msgs {summ['started']} (expect 0/0/0)")
        else:
            pm = [m for m in ml if _m("probe_main", m)]
            j.add("main-executed", len(pm) == 1 and summ["started"] == 1,
                  f"probe main-exec lines {len(pm)} (expect 1), Started msgs {summ['started']} (expect 1) [positive control]")
    # ---- handler (OnFailure instance) ----
    hu = a.get("handler")
    hlines = []
    hinv = None
    if hu:
        hv = unit_view(entries, hu)
        allh = [(classify_proc(e), s(e, "MESSAGE"), e) for e in hv["procs"]]
        mine = terminals(allh, "alert", inv)
        every = terminals(allh, "alert")
        hc = a.get("handler_class")
        if hc == "none":
            j.add("handler-not-run", not hv["procs"] and not hv["manager"],
                  f"{hu}: process entries {len(hv['procs'])}, manager entries {len(hv['manager'])} (expect none)")
        elif hc == "entryfail":
            fr = [(s(e, "INVOCATION_ID"), s(e, "UNIT_RESULT")) for e in hv["manager"] if s(e, "MESSAGE_ID") == MID_FAILURE_RESULT]
            j.add("handler-failed-before-entry", len(fr) == 1 and not every and not [c for c, _, _ in allh if c == "death-alert"],
                  f"{hu}: failure results {fr} (expect one), helper terminal records {len(every)} (expect 0)")
        elif hc:
            _term_check(j, "handler-terminal", mine, hc if hc != "REFUSED_START" else "REFUSED_START")
            j.add("handler-no-misattribution", all(t["invocation"] == inv for t in every),
                  f"every handler terminal record in the window names {inv}: {[t['invocation'] for t in every]}")
            if len(mine) == 1:
                hinv = [s(e, "_SYSTEMD_INVOCATION_ID") for c, m, e in allh if re.search(PATTERNS["terminal"], m or "")
                        and re.search(PATTERNS["terminal"], m).group(3) == inv][0]
                hlines = [m for c, m, e in allh if s(e, "_SYSTEMD_INVOCATION_ID") == hinv]
                ok_s = mgr_msgs(hv, hinv, MID_SUCCESS)
                bad_r = [s(e, "UNIT_RESULT") for e in mgr_msgs(hv, hinv, MID_FAILURE_RESULT)]
                hr = a.get("handler_result", "success")
                if hr == "success":
                    j.add("handler-result", len(ok_s) == 1 and not bad_r, f"handler {hinv}: deactivated-successfully {len(ok_s)}, failure results {bad_r}")
                elif hr == "failed":
                    j.add("handler-result", len(bad_r) == 1 and not ok_s, f"handler {hinv}: failure results {bad_r} (expect one: visible failure)")
                else:
                    j.add("handler-result", "RECORDED", f"handler {hinv}: success {len(ok_s)}, failure results {bad_r}")
                if hc == "REFUSED_START":
                    cb = [m for m in hlines if _m("callback", m) and re.search(PATTERNS["callback"], m).group(3) == "REFUSED_START"]
                    j.add("handler-journal-only", len(cb) == 1 and not legs(hlines),
                          f"CALLBACK class=REFUSED_START lines {len(cb)} (expect 1), incident lines {[x[0] for x in legs(hlines)]} (expect none)")
                    pc = a.get("precommand")
                    if pc:
                        j.add("handler-precommand", len(cb) == 1 and f" precommand={pc} " in cb[0] + " ",
                              f"handler CALLBACK attributes precommand={pc}: {cb[:1]}")
        summ["handler_invocations"] = hv["invs_manager"]
    # ---- incident lines (start gate, post-stop, handler) for this invocation, in JOURNAL order ----
    msgs = [s(x, "MESSAGE") for x in entries if s(x, "_PID") != "1" and (
        (s(x, "_SYSTEMD_UNIT") == unit and s(x, "_SYSTEMD_INVOCATION_ID") == inv)
        or (hu and hinv and s(x, "_SYSTEMD_UNIT") == hu and s(x, "_SYSTEMD_INVOCATION_ID") == hinv))]
    found = [x for x in legs(msgs)]
    summ["legs"] = [(x[0], x[1], x[2]) for x in found]
    mis = [x for x in found if x[2] != inv]
    if found:
        j.add("incident-correlated", not mis, f"incident lines naming another id: {[(x[0], x[2]) for x in mis]} (expect none: incident id = invocation)")
    lg = a.get("legs")
    names = [x[0] for x in found]
    st = {}
    for x in found:
        st.setdefault(x[0], x[1])
    if lg == "none":
        j.add("no-incident-lines", not found, f"incident lines {summ['legs']} (expect none)")
    elif lg in ("ordered", "sync"):
        first = {n: names.index(n) for n in set(names)}
        want = ["incident", "leg_halt", "leg_rb"] + (["leg_trip", "leg_alert", "handled"] if lg == "ordered" else [])
        present = all(n in first for n in want)
        order = present and all(first[want[k]] < first[want[k + 1]] for k in range(len(want) - 1))
        once = all(names.count(n) == 1 for n in ("leg_halt", "leg_rb", "leg_trip", "leg_alert") if n in want)
        j.add(f"incident-{lg}", present and order and once,
              f"journal order {names} (expect {want}: incident preserved, HALT first, RESTART_BLOCK second, then TRIP, alert; each leg once)")
        j.add("leg-halt", st.get("leg_halt") == "CONFIRMED", f"HALT leg {st.get('leg_halt')}")
        j.add("leg-restart-block", st.get("leg_rb") == "CONFIRMED", f"RESTART_BLOCK leg {st.get('leg_rb')}")
        if lg == "sync":
            j.add("legs-pending", "leg_trip" not in names and "leg_alert" not in names, f"TRIP/alert lines {[n for n in names if n in ('leg_trip', 'leg_alert')]} (expect none: pending)")
    elif lg == "replay":
        j.add("incident-replay", "leg_halt" not in names and "leg_rb" not in names and names.count("leg_trip") == 1
              and names.count("leg_alert") == 1 and names.count("handled") == 1,
              f"replayed lines {names} (expect only the unfinished TRIP and alert legs once, one HANDLED)")
    if a.get("trip_leg"):
        j.add("leg-trip", st.get("leg_trip") == a["trip_leg"], f"TRIP leg {st.get('leg_trip')} (expect {a['trip_leg']})")
    if a.get("alert_leg") and a["alert_leg"] != "any":
        j.add("leg-alert", st.get("leg_alert") == a["alert_leg"], f"alert leg {st.get('leg_alert')} (expect {a['alert_leg']})")
    # ---- writer TRIPs (whole window) ----
    wt = writer_trips(entries)
    summ["writer_trips"] = wt
    ntr = a.get("trips")
    if ntr is not None:
        if ntr == "any":
            j.add("writer-trips", "RECORDED", f"STATE-WRITER-TRIP lines {len(wt)}")
        else:
            j.add("writer-trips", len(wt) == int(ntr), f"STATE-WRITER-TRIP lines {len(wt)} (expect {ntr})")
        if wt and a.get("jarvis_uid"):
            okf = [t for t in wt if t["ok_format"] and t["peer_uid"] == a["jarvis_uid"] and t["code"] == "TRIPPED"]
            j.add("writer-trip-peer", len(okf) == len(wt), f"full-format, peer_uid={a['jarvis_uid']} (manifest reader), code=TRIPPED: {len(okf)}/{len(wt)}")
            tl = [x[3] for x in found if x[0] == "leg_trip" and x[1] == "CONFIRMED"]
            pairs = sorted((re.search(CORR_IN_LINE, m).group(1), re.search(PEERPID_IN_LINE, m).group(1))
                           for m in tl if re.search(CORR_IN_LINE, m) and re.search(PEERPID_IN_LINE, m))
            wpairs = sorted((t["correlation_id"], t["peer_pid"]) for t in wt)
            j.add("writer-trip-correlated", pairs == wpairs and len(pairs) == len(wt),
                  f"interlock TRIP legs (correlation_id, child pid) {pairs} == writer (correlation_id, peer_pid) {wpairs}")
            uids = [re.search(PEERUID_IN_LINE, m).groups() for m in tl if re.search(PEERUID_IN_LINE, m)]
            j.add("trip-child-uid", len(uids) == len(tl) and all(u == (a["jarvis_uid"],) * 3 for u in uids),
                  f"TRIP child real/effective/saved uid {uids} == ({a['jarvis_uid']},)*3 (code CONFIRMs only with zero caps, no groups)")
    if not a.get("allow_check_error"):
        ce = [m for m in msgs if _m("check_error", m)]
        j.add("no-helper-error", not ce, f"helper error lines {ce[:3]} (expect none)")
    for rx in a.get("expect_line", []):
        n = sum(1 for m in msgs if m is not None and re.search(rx, m))
        j.add(f"expect-line:{rx[:40]}", n == 1, f"{n} matching lines (expect 1)")
    for rx in a.get("forbid_line", []):
        n = sum(1 for m in msgs if m is not None and re.search(rx, m))
        j.add(f"forbid-line:{rx[:40]}", n == 0, f"{n} matching lines (expect 0)")
    return j, summ


# ---------------------------------------------------------------- r13 inventory (COUNCIL-b6r1-interlock-v2-r2 Condition 2)
LOCKS = (".lock", ".handler.lock")
ACL_NAMES = ("system.posix_acl_access", "system.posix_acl_default")


def _meta(path):
    import hashlib
    import os
    import stat as st
    info = os.lstat(path)
    try:
        acl = sorted(n for n in os.listxattr(path, follow_symlinks=False) if n in ACL_NAMES)
    except OSError as exc:
        raise OSError(f"xattr {path}: {exc}") from None
    d = {"type": st.S_IFMT(info.st_mode), "dev": info.st_dev, "ino": info.st_ino, "uid": info.st_uid, "gid": info.st_gid,
         "mode": st.S_IMODE(info.st_mode), "nlink": info.st_nlink, "acl": acl}
    if st.S_ISREG(info.st_mode):
        d["size"] = info.st_size
        h = hashlib.sha256()
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        d["sha256"] = h.hexdigest()
    elif st.S_ISLNK(info.st_mode):
        d["target"] = os.readlink(path)
    return d


def inv_scan(dirs):
    """No-follow inventory of each directory: the parent, every entry (recursive, never following a symlink), the two
    lock names separately. Any failed scan/stat/xattr/hash is recorded as an error (the observation is invalid)."""
    import os
    import stat as st
    out = {"dirs": {}, "errors": []}
    for d in dirs:
        rec = {"parent": None, "entries": {}, "locks": {}}
        try:
            if not os.path.lexists(d):
                rec["parent"] = "ABSENT"
            else:
                rec["parent"] = _meta(d)
                if rec["parent"]["type"] != st.S_IFDIR:
                    out["errors"].append(f"{d}: not a directory")
                else:
                    for root, dnames, fnames in os.walk(d, followlinks=False, onerror=lambda e: out["errors"].append(f"walk {d}: {e}")):
                        for name in sorted(dnames + fnames):
                            p = os.path.join(root, name)
                            rel = os.path.relpath(p, d)
                            target = rec["locks"] if (root == d and name in LOCKS) else rec["entries"]
                            target[rel] = _meta(p)
        except Exception as exc:  # noqa: BLE001 - invalidates the observation
            out["errors"].append(f"{d}: {type(exc).__name__}: {exc}")
        out["dirs"][d] = rec
    return out


def inv_compare(a, b, record_dir):
    """CHECK rows for an unchanged-inventory proof (Condition 2)."""
    j = Judge()
    errs = a.get("errors", []) + b.get("errors", [])
    j.add("inventory-valid", not errs, f"scan errors {errs[:3]} (any error invalidates the observation)")
    for d in sorted(set(a["dirs"]) | set(b["dirs"])):
        ra, rb = a["dirs"].get(d), b["dirs"].get(d)
        if ra is None or rb is None:
            j.add(f"inventory-{d}", False, "directory missing from one capture")
            continue
        pa, pb = ra["parent"], rb["parent"]
        keys = ("type", "dev", "ino", "uid", "gid", "mode", "acl")
        same_parent = (pa == pb == "ABSENT") or (isinstance(pa, dict) and isinstance(pb, dict) and all(pa[k] == pb[k] for k in keys))
        j.add(f"parent:{d}", same_parent, f"identity+custody (type, dev, inode, owner, mode, ACL; size/times excluded) {'equal' if same_parent else f'{pa} -> {pb}'}")
        ea, eb = ra["entries"], rb["entries"]
        diff = sorted(k for k in set(ea) | set(eb) if ea.get(k) != eb.get(k))
        j.add(f"entries:{d}", not diff, f"{len(ea)} entries; changed/added/removed: {diff[:5]}")
        for lk in LOCKS:
            la, lb = ra["locks"].get(lk), rb["locks"].get(lk)
            if d != record_dir:
                j.add(f"lock:{d}/{lk}", la is None and lb is None, f"no lock name expected in {d}: before {la is not None}, after {lb is not None}")
                continue
            if la is None:
                ok = lb is None or (lb["type"] == 0o100000 and lb["uid"] == 0 and lb["gid"] == 0 and lb["mode"] == 0o600
                                    and lb["nlink"] == 1 and not lb["acl"] and isinstance(pb, dict) and lb["dev"] == pb["dev"])
                shown = "absent" if lb is None else {k: lb[k] for k in ("uid", "gid", "mode", "nlink", "acl", "dev")}
                j.add(f"lock:{lk}", ok, f"absent before; after: {shown} (may appear only as root:root 0600, 1 link, regular, no ACL, record mount)")
            else:
                ok = lb is not None and all(la[k] == lb[k] for k in ("type", "dev", "ino", "uid", "gid", "mode", "nlink", "acl"))
                j.add(f"lock:{lk}", ok, f"pre-existing lock keeps identity and custody: {'yes' if ok else f'{la} -> {lb}'}")
    return j


def ready(entries, a):
    """Bounded-wait predicate: the manager finished the start job (job) / deactivated the unit (stopped), and the
    handler instance wrote its terminal record for this invocation and deactivated (handler); end marker (mark)."""
    unit = a["unit"]
    v = unit_view(entries, unit)
    invs = sorted(set(v["invs_manager"]) | set(v["invs_procs"]))
    if len(invs) != 1:
        return False, f"invocations {invs}"
    inv = invs[0]
    need = a.get("need", "job").split(",")
    if "job" in need and not (mgr_msgs(v, inv, MID_STARTED) or mgr_msgs(v, inv, MID_FAILED)):
        return False, "start job not finished"
    if "stopped" in need and not (mgr_msgs(v, inv, MID_SUCCESS) or mgr_msgs(v, inv, MID_FAILURE_RESULT)):
        return False, "unit not deactivated"
    hu = a.get("handler")
    if "handler" in need and hu:
        hv = unit_view(entries, hu)
        allh = [(classify_proc(e), s(e, "MESSAGE"), e) for e in hv["procs"]]
        mine = [e for c, m, e in allh if re.search(PATTERNS["terminal"], m or "") and re.search(PATTERNS["terminal"], m).group(3) == inv]
        if not mine:
            return False, "no handler terminal record yet"
        hinv = s(mine[-1], "_SYSTEMD_INVOCATION_ID")
        if not (mgr_msgs(hv, hinv, MID_SUCCESS) or mgr_msgs(hv, hinv, MID_FAILURE_RESULT)):
            return False, "handler not deactivated yet"
    if "mark" in need and a.get("mark_end") not in markers(entries):
        return False, "end marker not yet readable"
    return True, f"ready invocation {inv}"


def parse_args(argv):
    a = {"expect_line": [], "forbid_line": []}
    for x in argv:
        k, sep, val = x.partition("=")
        if not sep or not k.startswith("--"):
            raise SystemExit(f"bad argument {x!r} (use --key=value)")
        k = k[2:].replace("-", "_")
        if k in ("expect_line", "forbid_line"):
            a[k].append(val)
        else:
            a[k] = val
    return a


def main(argv):
    if len(argv) < 2:
        raise SystemExit("usage: ilj.py judge|ready|summary CAPTURE --key=value ... | cursor-of CAPTURE MESSAGE")
    cmd, path = argv[0], argv[1]
    if cmd == "inv-scan":       # inv-scan OUT.json DIR... (root; no-follow)
        res = inv_scan(argv[2:])
        with open(path, "w", encoding="ascii") as fh:
            json.dump(res, fh, sort_keys=True)
            fh.write("\n")
        print(f"SCAN|{len(res['errors'])} errors")
        return 0 if not res["errors"] else 1
    if cmd == "inv-compare":    # inv-compare A.json B.json RECORD_DIR
        with open(path, encoding="ascii") as fa, open(argv[2], encoding="ascii") as fb:
            j = inv_compare(json.load(fa), json.load(fb), argv[3])
        for name, st_, ev in j.rows:
            print(f"CHECK|{name}|{st_}|{ev}")
        return 0
    if cmd == "cursor-of":
        entries, bad = load(path)
        c = [s(e, "__CURSOR") for e in entries if s(e, "SYSLOG_IDENTIFIER") == MARK_TAG and s(e, "MESSAGE") == argv[2]]
        if bad or len(c) != 1 or not c[0]:
            print(f"NONE marker found {len(c)}x, malformed {len(bad)}")
            return 1
        print(c[0])
        return 0
    a = parse_args(argv[2:])
    if not a.get("unit"):
        raise SystemExit("--unit= required")
    try:
        entries, bad = load(path)
    except OSError as exc:
        print(f"CHECK|capture-read|FAIL|cannot read capture {path}: {exc}")
        print("INV|None")
        return 2
    if cmd == "ready":
        ok, why = ready(entries, a) if not bad else (False, f"malformed lines {bad[:5]}")
        print(("READY|" if ok else "WAIT|") + why)
        return 0 if ok else 1
    if cmd == "summary":
        print(json.dumps(summarize(entries, a["unit"], a.get("inv")), sort_keys=True))
        return 0
    if cmd == "judge":
        j, summ = judge(entries, bad, a)
        for name, st, ev in j.rows:
            print(f"CHECK|{name}|{st}|{ev}")
        if a.get("summary_out"):
            with open(a["summary_out"], "w", encoding="ascii", errors="backslashreplace") as fh:
                json.dump(summ, fh, sort_keys=True, default=str)
                fh.write("\n")
        print(f"INV|{summ.get('invocation')}")
        return 0
    raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
