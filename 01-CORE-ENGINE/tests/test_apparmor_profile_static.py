"""WP-B B-T22 (CONTRACT-B6-R1 6 WP-B, 8.4): static checks of the state
writer's AppArmor profile deploy/apparmor/jarvis-state (W).

The exact file, /proc, xattr and unix rules stay UNVERIFIED until the
complain-mode census on VM clone A (RQ-3) and its re-review; this test pins
the committed text to the section 8.4 list and its invariants. Negative
control: the NTI r1 kit profile (D:/jarvis-work/build/nti/x0-setup.sh
write_profile, placeholders substituted) must fail.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "deploy" / "apparmor" / "jarvis-state"

# Section 8.4 rule list, in order (comments excluded).
SECTION_8_4_RULES = [
    "abi <abi/4.0>,",
    "include <tunables/global>",
    "profile jarvis-state flags=(enforce, attach_disconnected) {",
    "audit deny /** x,",
    "deny network inet,",
    "deny network inet6,",
    "signal (receive) peer=unconfined,",
    "unix (receive, send, accept, getattr, getopt, setopt, shutdown) type=seqpacket,",
    "/usr/bin/python3.12 mr,",
    "/usr/lib/python3.12/ r,",
    "/usr/lib/python3.12/** r,",
    "/usr/lib/python3.12/lib-dynload/*.so mr,",
    "/usr/lib/x86_64-linux-gnu/*.so* mr,",
    "/etc/ld.so.cache r,",
    "/etc/localtime r,",
    "/usr/share/zoneinfo/Etc/UTC r,",
    "/usr/lib/locale/locale-archive r,",
    "/usr/lib/x86_64-linux-gnu/gconv/gconv-modules.cache r,",
    "/etc/ssl/openssl.cnf r,",
    "/etc/passwd r,",
    "/etc/group r,",
    "/etc/nsswitch.conf r,",
    "/ r, /etc/ r, /srv/ r, /srv/jarvis/ r,",
    "/etc/jarvis/ r,",
    "/etc/jarvis/** r,",
    "/srv/jarvis/app/ r,",
    "/srv/jarvis/app/** r,",
    "/srv/jarvis/state/ r,",
    "/srv/jarvis/state/** rwk,",
    "/srv/jarvis/safety/ r,",
    "/srv/jarvis/safety/** rwk,",
    "owner @{PROC}/@{pid}/status r,",
    "owner @{PROC}/@{pid}/mountinfo r,",
    "owner @{PROC}/@{pid}/fdinfo/* r,",
    "owner @{PROC}/@{pid}/fd/ r,",
    "@{PROC}/@{pid}/cgroup r,",
    "@{PROC}/sys/kernel/random/boot_id r,",
    "@{PROC}/sys/kernel/yama/ptrace_scope r,",
    "@{PROC}/@{pid}/stat r,",
    "signal (send) set=(kill) peer=jarvis-state,",
    "signal (receive) set=(kill) peer=jarvis-state,",
    "/dev/null rw,",
    "/dev/urandom r,",
    "}",
]

# NTI r1 kit profile text (negative control), $1=jarvis-nti-x, $2="flags=(enforce) ".
NTI_R1_KIT_PROFILE = """# Experimental draft of the NTI paper's jarvis-nti profile (section 1.2, E2). Test VM only.
abi <abi/4.0>,
include <tunables/global>

profile jarvis-nti-x flags=(enforce) {
  include <abstractions/base>

  # interpreter and stdlib: read + map, never exec (no x rule anywhere in this profile)
  /usr/bin/python3* rm,
  /usr/lib/python3*/ r,
  /usr/lib/python3*/** r,
  /usr/lib/python3*/**.so mr,
  /usr/lib/python3/dist-packages/ r,
  /usr/lib/python3/dist-packages/** r,
  /usr/local/lib/python3*/** r,
  /etc/python3*/** r,

  # bound executables: read only (identity check by fstat), no m, no x
  /opt/jarvis/ r,
  /opt/jarvis/codex/ r,
  /opt/jarvis/codex/bin/ r,
  /opt/jarvis/codex/bin/codex r,
  /usr/bin/systemctl r,

  # code and harness: read only
  /srv/jarvis/nti-x/ r,
  /srv/jarvis/app/ r,
  /srv/jarvis/app/** r,
  /srv/jarvis/nti-x/lib/ r,
  /srv/jarvis/nti-x/lib/** r,

  # each unit's own paths
  /srv/jarvis/nti-x/ws/ rw,
  /srv/jarvis/nti-x/ws/** rwk,
  /srv/jarvis/nti-x/data/ rw,
  /srv/jarvis/nti-x/data/** rwk,
  /srv/jarvis/nti-x/state/ r,
  /srv/jarvis/nti-x/state/** rk,
  /srv/jarvis/nti-x/etc/ r,
  /srv/jarvis/nti-x/etc/** r,
  /srv/jarvis/nti-x/out/ r,
  /srv/jarvis/nti-x/out/** rw,
  /run/jarvis-nti-x/halt.sock rw,

  owner @{PROC}/@{pid}/** r,
  @{PROC}/sys/kernel/random/boot_id r,
  @{PROC}/sys/vm/memfd_noexec r,

  unix (send, receive, getattr, getopt, setopt, shutdown) type=stream,
  unix (create, connect, send, receive, getattr, getopt, setopt, shutdown) type=seqpacket,
  signal (send, receive) peer=jarvis-nti-x,

  deny /run/systemd/private rw,
  deny /run/dbus/** rw,
  deny network inet,
  deny network inet6,
  deny ptrace,
  deny /srv/** m,
  deny /var/** m,
  deny /tmp/** m,
  deny /dev/shm/** m,
}
"""

_EXEC_PERMS = re.compile(r"(?<![a-z])(?:[iupcIUPC]?x|pix|cix|Pix|Cix)(?![a-z])")


def rules(text):
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")]


def _split_file_rules(rule):
    """Split one line into comma-terminated rules ("/ r, /etc/ r," -> 2)."""
    return [part.strip() + "," for part in rule.rstrip(",").split(",") if part.strip()]


def problems(text):
    found = []
    lines = rules(text)
    if "audit deny /** x," not in lines:
        found.append("missing audit deny /** x,")
    if "signal (receive) peer=unconfined," not in lines:
        found.append("missing signal (receive) peer=unconfined,")
    for net in ("deny network inet,", "deny network inet6,"):
        if net not in lines:
            found.append(f"missing {net}")
    for line in lines:
        if line.startswith("include <abstractions/"):
            found.append(f"abstraction include: {line}")
        if re.match(r"^(audit\s+)?(allow\s+)?capability\b", line):
            found.append(f"capability allow: {line}")
        if line.startswith("unix") and re.search(r"\bcreate\b", line):
            found.append(f"unix create: {line}")
        if line.startswith(("deny", "audit deny", "abi", "include", "profile", "}", "signal",
                            "unix")):
            continue
        for rule in _split_file_rules(line):
            body = rule.rstrip(",").split()
            # any x in a file permission set (x, ix, px, cx, ux, Px, Cx, Ux, pix, cix, ...)
            if len(body) >= 2 and ("x" in body[-1] or _EXEC_PERMS.search(body[-1])):
                found.append(f"exec-capable allow rule: {rule}")
    if lines != SECTION_8_4_RULES:
        found.append("rule list differs from section 8.4")
    return found


def test_b_t22_committed_profile_passes():
    text = PROFILE.read_text(encoding="ascii")
    assert problems(text) == []
    assert b"\r" not in PROFILE.read_bytes()


def test_b_t22_profile_has_no_ptrace_mount_or_network_allow():
    lines = rules(PROFILE.read_text(encoding="ascii"))
    for line in lines:
        assert not re.match(r"^(allow\s+)?(ptrace|mount|umount|pivot_root|network|dbus)\b", line)
        assert not line.startswith("change_profile")
    assert not [l for l in lines if l.startswith("signal (send)") and "peer=jarvis-state" not in l]


def test_b_t22_negative_control_nti_r1_kit_profile_fails():
    found = problems(NTI_R1_KIT_PROFILE)
    assert "missing audit deny /** x," in found
    assert "missing signal (receive) peer=unconfined," in found
    assert any(f.startswith("abstraction include") for f in found)
    assert any(f.startswith("unix create") for f in found)
    assert "rule list differs from section 8.4" in found


@pytest.mark.parametrize("bad_rule", [
    "/usr/bin/python3.12 mrix,", "/bin/** px,", "/bin/true Ux,", "/x cx,", "/y pix,",
    "/z Cix,", "/w ux,", "/v x,",
])
def test_b_t22_exec_rules_detected(bad_rule):
    text = PROFILE.read_text(encoding="ascii").replace("/dev/urandom r,", bad_rule)
    assert any(f.startswith("exec-capable allow rule") for f in problems(text))


@pytest.mark.parametrize("header", [
    "profile jarvis-state flags=(enforce) {",
    "profile jarvis-state flags=(complain, attach_disconnected) {",
    "profile jarvis-state flags=(enforce, attach_disconnected, unconfined) {",
    "profile jarvis-state flags=(attach_disconnected) {",
    "profile jarvis-state {",
])
def test_b_t22_header_must_be_enforce_attach_disconnected(header):
    # COUNCIL-b6r1-a14-apparmor-r2 condition 1: enforce + attach_disconnected, nothing else.
    text = PROFILE.read_text(encoding="ascii").replace(
        "profile jarvis-state flags=(enforce, attach_disconnected) {", header)
    assert "rule list differs from section 8.4" in problems(text)


@pytest.mark.parametrize("extra", ["capability setuid,", "include <abstractions/base>",
                                   "unix (create) type=seqpacket,", "network unix stream,",
                                   # r2 condition 2: no UNIX-stream allow or quiet deny.
                                   "unix (connect, send, receive) type=stream,",
                                   "deny unix type=stream,"])
def test_b_t22_extra_rules_detected(extra):
    text = PROFILE.read_text(encoding="ascii").replace("/dev/urandom r,", "/dev/urandom r,\n  " + extra)
    assert problems(text) != []
