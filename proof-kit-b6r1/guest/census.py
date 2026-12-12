#!/usr/bin/python3 -I
"""census.py - DIAG only (COUNCIL-b6r1-a14-apparmor-r1). Not production code.

Reads `journalctl -o json` lines (kernel + audit transports) on stdin and prints:
  - one TSV row per unique AppArmor record for profile jarvis-state (or a child):
      count  apparmor  operation  class  name  requested_mask  denied_mask  info  comm  extra
  - LOSS rows for every audit-loss / rate-limit notice (same patterns as deploy/state/jarvis-state-tripwire _LOSS)
  - BOUNDS row: first/last audit serial and realtime of the jarvis-state records
Exit 0 (the caller checks the counts printed in the SUMMARY line). r5 (COUNCIL-b6r1-a14-apparmor-r2 condition 5):
with --strict, exit 3 if any input line is unparseable (the evidence is then invalid), exit 4 if stdin is unreadable.
"""
import json, re, sys

KV = re.compile(r'(\w+)=("([^"]*)"|\S+)')
LOSS = re.compile(r"audit_lost=|audit: rate limit exceeded|audit: backlog limit exceeded|"
                  r"hold queue overflow|callbacks suppressed|audit: printk limit exceeded")
SERIAL = re.compile(r"audit\((\d+\.\d+):(\d+)\)")


def fields(msg):
    out = {}
    for m in KV.finditer(msg):
        out[m.group(1)] = m.group(3) if m.group(3) is not None else m.group(2)
    return out


def main():
    strict = "--strict" in sys.argv[1:]
    rows, loss, serials, bad, nlines = {}, [], [], 0, 0
    try:
        lines = list(sys.stdin)
    except Exception as exc:
        print(f"SUMMARY\tunreadable={type(exc).__name__}")
        return 4 if strict else 0
    for raw in lines:
        if not raw.strip():
            continue
        nlines += 1
        try:
            e = json.loads(raw)
            msg = e.get("MESSAGE", "")
            if isinstance(msg, list):
                msg = bytes(msg).decode("utf-8", "replace")
        except Exception:
            bad += 1
            continue
        if LOSS.search(msg):
            loss.append(f"{e.get('__REALTIME_TIMESTAMP', '?')} {msg[:300]}")
        if "apparmor=" not in msg:
            continue
        f = fields(msg)
        prof = f.get("profile", "")
        if prof != "jarvis-state" and not prof.startswith("jarvis-state//"):
            continue
        m = SERIAL.search(msg)
        if m:
            serials.append((int(m.group(2)), m.group(1)))
        extra = ";".join(f"{k}={f[k]}" for k in ("signal", "peer", "family", "sock_type", "protocol", "addr",
                                                  "peer_addr", "capname", "target", "fsuid", "ouid") if k in f)
        key = (f.get("apparmor", ""), f.get("operation", ""), f.get("class", ""), f.get("name", ""),
               f.get("requested_mask", ""), f.get("denied_mask", ""), f.get("info", ""), f.get("comm", ""),
               extra.replace(f"fsuid={f.get('fsuid', '')}", f"fsuid={f.get('fsuid', '')}"))
        rows[key] = rows.get(key, 0) + 1
    for key in sorted(rows, key=lambda k: (k[1], k[3], k[4])):
        print("ROW\t" + str(rows[key]) + "\t" + "\t".join(key))
    for line in loss:
        print("LOSS\t" + line)
    if serials:
        serials.sort()
        print(f"BOUNDS\tfirst_serial={serials[0][0]}@{serials[0][1]}\tlast_serial={serials[-1][0]}@{serials[-1][1]}")
    else:
        print("BOUNDS\tnone")
    n_allowed = sum(c for k, c in rows.items() if k[0] == "ALLOWED")
    n_denied = sum(c for k, c in rows.items() if k[0] == "DENIED")
    print(f"SUMMARY\tunique={len(rows)}\tallowed={n_allowed}\tdenied={n_denied}\tloss={len(loss)}\tunparsable={bad}\tlines={nlines}")
    return 3 if (strict and bad) else 0


if __name__ == "__main__":
    raise SystemExit(main())
