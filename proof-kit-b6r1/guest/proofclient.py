#!/usr/bin/python3 -I
"""proofclient.py - raw CONTRACT-B6-R1 section 3 protocol probe for the VM proof (not production code).

Independent of core.state_client on purpose: it shows exactly what the writer sends back
(reply bytes, every SCM_CREDENTIALS record, SO_PEERCRED of the client socket), so A15/A16/A19(d)/
A24/V9-3/V9-6 evidence does not depend on the client under test. Canonical encoding is imported
from the installed app (core.safety_binding.canonical), the same function the writer uses.

Usage (prints one JSON object per exchange on stdout; exit 0 if an exchange happened):
  proofclient.py call  --sock control|state --verb VERB [--args JSON] [--id HEX] [--timeout S]
  proofclient.py raw   --sock control|state (--noncanonical | --pad-to N) [--verb VERB]
  proofclient.py replay --sock control|state           # same id twice -> second must be ERR_REPLAY
  proofclient.py connect --sock control|state          # connect only (A19(e) nobody -> EACCES)
"""
import argparse, errno, json, os, secrets, socket, struct, sys

sys.path.insert(0, "/srv/jarvis/app")
from core.safety_binding import canonical  # noqa: E402

RUN = "/run/jarvis-state"
CAP = 196608
UCRED = struct.Struct("iII")  # pid_t pid; uid_t uid; gid_t gid


def path(sock):
    return f"{RUN}/{sock}.sock"


def connect(sock):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
    for opt in (socket.SO_SNDBUF, socket.SO_RCVBUF):
        try:
            s.setsockopt(socket.SOL_SOCKET, opt, 2 * CAP)
        except OSError:
            pass
    s.connect(path(sock))
    return s


def peercred(s):
    raw = s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, UCRED.size)
    pid, uid, gid = UCRED.unpack(raw)
    return {"pid": pid, "uid": uid, "gid": gid}


def exchange(sock, payload, timeout):
    rec = {"sock": sock, "sent_bytes": len(payload), "so_peercred": None, "creds": [],
           "reply": None, "reply_len": None, "msg_flags": None, "error": None}
    try:
        s = connect(sock)
    except OSError as exc:
        rec["error"] = f"connect: {type(exc).__name__}: errno={exc.errno} {exc.strerror}"
        return rec
    try:
        rec["so_peercred"] = peercred(s)
        rec["sndbuf"] = s.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF)
        s.settimeout(timeout)
        try:
            s.send(payload)
        except OSError as exc:
            rec["error"] = f"send: {type(exc).__name__}: errno={exc.errno} {exc.strerror}"
            return rec
        try:
            data, anc, flags, _ = s.recvmsg(CAP + 1, socket.CMSG_SPACE(UCRED.size) * 4)
        except socket.timeout:
            rec["error"] = "recv: TIMEOUT"
            return rec
        except OSError as exc:
            rec["error"] = f"recv: {type(exc).__name__}: errno={exc.errno} {exc.strerror}"
            return rec
        rec["msg_flags"] = flags
        rec["msg_trunc"] = bool(flags & socket.MSG_TRUNC)
        rec["msg_ctrunc"] = bool(flags & socket.MSG_CTRUNC)
        for level, typ, cdata in anc:
            if level == socket.SOL_SOCKET and typ == socket.SCM_CREDENTIALS and len(cdata) == UCRED.size:
                pid, uid, gid = UCRED.unpack(cdata)
                rec["creds"].append({"pid": pid, "uid": uid, "gid": gid})
            else:
                rec["creds"].append({"other_cmsg": [level, typ, len(cdata)]})
        rec["reply_len"] = len(data)
        if not data:
            rec["error"] = "EOF (empty message)"
        else:
            try:
                rec["reply"] = json.loads(data.decode("ascii"))
            except Exception as exc:  # record, do not interpret
                rec["error"] = f"reply not JSON: {type(exc).__name__}"
                rec["reply_head"] = data[:200].decode("latin-1")
        return rec
    finally:
        s.close()


def request(verb, args, rid=None):
    return {"v": 1, "id": rid or secrets.token_hex(16), "verb": verb, "args": args}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["call", "raw", "replay", "connect"])
    ap.add_argument("--sock", choices=["control", "state"], required=True)
    ap.add_argument("--verb", default="PING")
    ap.add_argument("--args", default="{}")
    ap.add_argument("--id")
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--noncanonical", action="store_true")
    ap.add_argument("--pad-to", type=int)
    a = ap.parse_args()
    who = {"uid": os.getuid(), "gid": os.getgid(), "pid": os.getpid()}
    if a.mode == "connect":
        try:
            connect(a.sock).close()
            print(json.dumps({"who": who, "connect": "ok"}))
        except OSError as exc:
            print(json.dumps({"who": who, "connect": "error", "errno": exc.errno,
                              "errname": errno.errorcode.get(exc.errno, "?")}))
        return 0
    req = request(a.verb, json.loads(a.args), a.id)
    if a.mode == "call":
        out = exchange(a.sock, canonical(req), a.timeout)
        out.update(request=req, who=who)
        print(json.dumps(out, sort_keys=True))
        return 0
    if a.mode == "replay":
        b = canonical(req)
        first = exchange(a.sock, b, a.timeout)
        second = exchange(a.sock, b, a.timeout)
        print(json.dumps({"who": who, "request": req, "first": first, "second": second}, sort_keys=True))
        return 0
    # raw
    if a.noncanonical:
        payload = (json.dumps(req, indent=1) + "\n").encode("ascii")  # spaces/newlines: non-canonical
    else:
        base = canonical(req)
        payload = base + b" " * max(0, a.pad_to - len(base))  # oversize / padded frame
    out = exchange(a.sock, payload, a.timeout)
    out.update(request=req, who=who, raw_mode="noncanonical" if a.noncanonical else f"pad-to-{a.pad_to}")
    print(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
