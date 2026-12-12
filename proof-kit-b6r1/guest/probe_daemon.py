# probe_daemon.py - PROOF-ONLY inert probe for the interlock v2 VM proof (COUNCIL-b6r1-interlock-v2-r1 Condition 6).
# Runs as jarvis as the ExecStart of jarvis-platform.service ONLY while the proof-only drop-in
# jarvis-platform.service.d/20-b6r1-probe.conf is installed (il-lib.sh il_probe_on; removed at A27i-9). It runs inside
# the real unit's confinement, after the real interlock pre-commands, and does nothing but: announce its execution,
# wait, and on SIGTERM optionally write the daemon clean-exit marker through the REAL marker writer
# (core.interlock_marker) and exit with the chosen status. It proves only the components it executes. LF, no BOM.
#
# Behaviour comes from one line of options in the root-written mode file (--mode-file PATH, default
# /run/b6r1-probe-mode), so the hashed probe drop-in stays byte-identical across cases:
#   --no-marker            on SIGTERM exit without writing the marker (exit 0 without marker -> markerless outcome)
#   --exit-on-term N       exit status after SIGTERM (default 0)
#   --ignore-term          ignore SIGTERM (stop timeout -> SIGKILL by the manager)
#   --exit-after S:N       exit N after S seconds without any signal
#   --marker-first         with --exit-after: write the marker before exiting (matching marker + abnormal exit)
#   --marker-now           write the marker right after start, then keep running (matching marker + later kill)
#   --stale-marker         write the marker with a stale INVOCATION_ID (32 x 'a'), then keep running
#   --hold-file PATH       after writing the marker on SIGTERM, wait (<= 60 s) until PATH exists before exiting
import os
import signal
import sys
import time

sys.path.insert(0, "/srv/jarvis/app")
CLI = sys.argv[1:]
MODE_FILE = CLI[CLI.index("--mode-file") + 1] if "--mode-file" in CLI else "/run/b6r1-probe-mode"
try:
    with open(MODE_FILE, encoding="ascii") as fh:
        ARGS = fh.read(512).split()
except OSError:
    ARGS = []


def opt(name, default=None):
    return ARGS[ARGS.index(name) + 1] if name in ARGS and ARGS.index(name) + 1 < len(ARGS) else default


def say(msg):
    print(msg, flush=True)


def write_marker(stale=False):
    # ALIGN-TO-CODE: the reviewed marker writer API (design section 3.3; RESULT-interlock-kit interface need 7).
    from core import interlock_marker  # noqa: E402  (imported only here: the probe proves the real writer)
    if stale:
        os.environ["INVOCATION_ID"] = "a" * 32
    interlock_marker.write_clean_exit_marker()
    say(f"B6R1-PROBE-MARKER written by core.interlock_marker stale={stale}")


def finish(status, marker):
    if marker:
        try:
            write_marker()
        except Exception as exc:  # noqa: BLE001
            say(f"B6R1-PROBE-MARKER failed: {type(exc).__name__}: {exc}")
            status = 1
    hold = opt("--hold-file")
    if hold:
        say(f"B6R1-PROBE-HOLD waiting for {hold}")
        deadline = time.monotonic() + 60
        while not os.path.exists(hold) and time.monotonic() < deadline:
            time.sleep(0.2)
        say(f"B6R1-PROBE-HOLD released={os.path.exists(hold)}")
    say(f"B6R1-PROBE-EXIT status={status}")
    os._exit(status)


def main():
    inv = os.environ.get("INVOCATION_ID", "-")
    r, e, s_ = os.getresuid()
    say(f"B6R1-PROBE-MAIN-EXEC invocation={inv} pid={os.getpid()} uid={r},{e},{s_} mode={' '.join(ARGS) or '-'}")
    term_status = int(opt("--exit-on-term", "0"))
    if "--ignore-term" in ARGS:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    else:
        signal.signal(signal.SIGTERM, lambda *_: finish(term_status, "--no-marker" not in ARGS))
    if "--marker-now" in ARGS or "--stale-marker" in ARGS:
        try:
            write_marker(stale="--stale-marker" in ARGS)
        except Exception as exc:  # noqa: BLE001
            say(f"B6R1-PROBE-MARKER failed: {type(exc).__name__}: {exc}")
    after = opt("--exit-after")
    if after:
        secs, _, status = after.partition(":")
        time.sleep(float(secs))
        finish(int(status or "1"), "--marker-first" in ARGS)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
