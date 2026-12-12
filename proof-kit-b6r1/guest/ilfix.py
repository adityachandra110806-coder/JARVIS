#!/usr/bin/python3 -I
# ilfix.py - PROOF-ONLY root record fixtures and record reader for the interlock v2 VM proof
# (COUNCIL-b6r1-interlock-v2-r1 Condition 6 "proof-only record fixtures"). Run as root: /usr/bin/python3 -I -B.
#   ilfix.py encode RELEASED                       -> exact record bytes on stdout
#   ilfix.py encode PENDING|CLEAN unit inv boot    -> exact record bytes on stdout (boot = kernel boot UUID)
#   ilfix.py parse FILE                            -> "state=.. unit=.. invocation=.. boot=.." (or "ERROR ..", exit 1)
# Encoding = jarvis-death-check record_bytes(): binding.canonical of RECORD_FIELDS, RECORD_VERSION 2, unit
# jarvis-platform.service; RELEASED names no invocation and no boot. The canonical encoder is the installed app's
# core.safety_binding.canonical (the function the helper uses through the maintenance loader). LF, no BOM.
import re
import sys

sys.path.insert(0, "/srv/jarvis/app")
from core.safety_binding import canonical  # noqa: E402

RECORD_FIELDS = ("record_version", "state", "unit", "invocation_id", "boot_id")
RECORD_VERSION = 2
UNIT = "jarvis-platform.service"
LIMIT = 512
ID = re.compile(r"^[0-9a-f]{32}$")
BOOT = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")


def _bytes(obj):
    out = canonical(obj)
    return out if isinstance(out, bytes) else out.encode("ascii")


def encode(state, unit=None, inv=None, boot=None):
    if state == "RELEASED":
        return _bytes(dict(zip(RECORD_FIELDS, (RECORD_VERSION, "RELEASED", UNIT, None, None))))
    if state not in ("PENDING", "CLEAN") or unit != UNIT or not ID.match(inv or "") or not BOOT.match(boot or ""):
        raise SystemExit(f"encode: bad arguments {state} {unit} {inv} {boot}")
    return _bytes(dict(zip(RECORD_FIELDS, (RECORD_VERSION, state, unit, inv, boot))))


def parse(raw):
    import json
    obj = json.loads(raw.decode("ascii"))
    if not isinstance(obj, dict) or sorted(obj) != sorted(RECORD_FIELDS):
        raise ValueError(f"fields {sorted(obj) if isinstance(obj, dict) else type(obj).__name__}")
    if _bytes(obj) != raw:
        raise ValueError("not canonical")
    if obj["record_version"] != RECORD_VERSION or obj["unit"] != UNIT:
        raise ValueError("not a layout-v2 record for the guarded unit")
    if obj["state"] == "RELEASED":
        if obj["invocation_id"] is not None or obj["boot_id"] is not None:
            raise ValueError("RELEASED names an invocation")
    elif obj["state"] in ("PENDING", "CLEAN"):
        if not ID.match(obj["invocation_id"] or "") or not BOOT.match(obj["boot_id"] or ""):
            raise ValueError("invocation or boot invalid")
    else:
        raise ValueError("unknown state")
    return obj


def main(argv):
    if argv[:1] == ["encode"] and len(argv) in (2, 5):
        sys.stdout.buffer.write(encode(*argv[1:5]))
        return 0
    if argv[:1] == ["parse"] and len(argv) == 2:
        try:
            with open(argv[1], "rb") as fh:
                raw = fh.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise ValueError("oversized")
            rec = parse(raw)
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR {type(exc).__name__}: {exc}")
            return 1
        print(f"state={rec['state']} unit={rec['unit']} invocation={rec['invocation_id'] or '-'} boot={rec['boot_id'] or '-'}")
        return 0
    raise SystemExit("usage: ilfix.py encode RELEASED | encode PENDING|CLEAN unit inv boot | parse FILE")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
