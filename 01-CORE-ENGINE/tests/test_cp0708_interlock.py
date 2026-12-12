"""Mount-policy and POSIX-ACL primitives used by the cp0708 interlock and helpers.

The protocol-1 interlock draft tests (marker in the store directory, F2-F4
fallbacks, exit-78 marker writer) were retired with interlock v2
(COUNCIL-b6r1-interlock-v2-r1); the v2 tests are in
tests/test_cp0708_interlock_v2.py.
"""

import errno
import os
import sys
from pathlib import Path

import pytest

from core import safety_binding as binding
from tests._cp0708_service_worker import TestDirectory

# --- Mount policy (Council COUNCIL-b6-sandbox-fix-scope-1208-r1 section 1) ---
# Synthetic /proc/self/mountinfo text and fake stat results: these run on every
# platform. Real Linux mount behaviour is proven by the VM re-run rows.

ROOT_LINE = "22 1 8:2 / / rw,relatime shared:1 - ext4 /dev/sda2 rw,errors=remount-ro"
ROOT_DEV = binding.linux_makedev(8, 2)
OTHER_DEV = binding.linux_makedev(0, 45)
DATA = ("/srv", "/srv/jarvis", "/srv/jarvis/data")


class FakeStat:
    def __init__(self, st_dev=ROOT_DEV):
        self.st_dev = st_dev


def selfbind(mount, parent, path, *, device="8:2", root=None, options="rw,relatime",
             fstype="ext4", source="/dev/sda2"):
    return (f"{mount} {parent} {device} {path if root is None else root} {path} {options} "
            f"shared:9 - {fstype} {source} rw")


def walk(lines, mounts, *, devices=None, policy=binding.SELF_BIND):
    """Admit /srv, /srv/jarvis, /srv/jarvis/data; ``mounts`` maps path -> mnt_id."""
    text = "\n".join((ROOT_LINE, *lines)) + "\n"
    walker = binding.MountWalk(policy, "22", FakeStat(),
                               table=lambda: binding.parse_mountinfo(text))
    for component in DATA:
        walker.admit(mounts.get(component, walker.mount),
                     FakeStat((devices or {}).get(component, ROOT_DEV)), Path(component))
    return walker.mount


def test_identity_self_bind_is_accepted_standalone():
    line = selfbind(30, 22, "/srv/jarvis/data")
    assert walk([line], {"/srv/jarvis/data": "30"}) == "30"


def test_identity_self_bind_is_accepted_nested():
    lines = [selfbind(30, 22, "/srv/jarvis"), selfbind(31, 30, "/srv/jarvis/data")]
    assert walk(lines, {"/srv/jarvis": "30", "/srv/jarvis/data": "31"}) == "31"


def test_no_extra_mount_needs_no_mount_table():
    def table():
        raise AssertionError("mount table read without a mount change")
    walker = binding.MountWalk(binding.SELF_BIND, "22", FakeStat(), table=table)
    for component in DATA:
        walker.admit("22", FakeStat(), Path(component))
    assert walker.mount == "22"


@pytest.mark.parametrize("lines, mounts, devices, reason", [
    pytest.param([selfbind(30, 22, "/srv/jarvis/data", root="/srv/other")],
                 {"/srv/jarvis/data": "30"}, None, "not an identity self-bind",
                 id="same-device-bind-of-different-directory"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data", root="/srv/jarvis/data/sub")],
                 {"/srv/jarvis/data": "30"}, None, "not an identity self-bind",
                 id="subdirectory-bind"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data", root="/srv/jarvis")],
                 {"/srv/jarvis/data": "30"}, None, "not an identity self-bind",
                 id="parent-bind"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data", device="0:45", root="/",
                           fstype="tmpfs", source="tmpfs")],
                 {"/srv/jarvis/data": "30"}, {"/srv/jarvis/data": OTHER_DEV},
                 "different device", id="tmpfs"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data", device="0:50", root="/",
                           fstype="overlay", source="overlay")],
                 {"/srv/jarvis/data": "30"}, {"/srv/jarvis/data": binding.linux_makedev(0, 50)},
                 "different device", id="overlay"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data", root="/srv/other"),
                  selfbind(31, 30, "/srv/jarvis/data", root="/srv/other")],
                 {"/srv/jarvis/data": "31"}, None, "not an identity self-bind",
                 id="self-bind-stacked-on-foreign-bind"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data", device="0:45", root="/",
                           fstype="tmpfs", source="tmpfs"),
                  selfbind(31, 30, "/srv/jarvis/data", device="0:45", root="/",
                           fstype="tmpfs", source="tmpfs")],
                 {"/srv/jarvis/data": "31"}, {"/srv/jarvis/data": OTHER_DEV},
                 "different device", id="self-bind-stacked-on-foreign-device"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data", options="rw,relatime,idmapped")],
                 {"/srv/jarvis/data": "30"}, None, "idmapped", id="idmapped-self-bind"),
    pytest.param([selfbind(30, 22, "/srv/jarvis"),
                  selfbind(31, 30, "/srv/jarvis/data", root="/srv/other")],
                 {"/srv/jarvis": "30", "/srv/jarvis/data": "31"}, None,
                 "not an identity self-bind", id="foreign-bind-nested-under-self-bind"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data")],
                 {"/srv/jarvis/data": "30"}, {"/srv/jarvis/data": OTHER_DEV},
                 "different device", id="st_dev-disagrees-with-mount-table"),
    pytest.param([selfbind(30, 22, "/srv/jarvis/data")],
                 {"/srv/jarvis": "30"}, None, "does not start at this component",
                 id="mount-observed-above-its-mountpoint"),
    pytest.param([], {"/srv/jarvis/data": "30"}, None, "absent from mount table",
                 id="mnt_id-absent-from-table"),
])
def test_mount_policy_refuses(lines, mounts, devices, reason):
    with pytest.raises(binding.BindingError, match=reason):
        walk(lines, mounts, devices=devices)


@pytest.mark.parametrize("root_line, reason", [
    ("22 1 0:33 /@ / rw,relatime shared:1 - btrfs /dev/sda2 rw,subvol=/@",
     "root mount is not the filesystem root"),
    ("22 1 8:3 / / rw,relatime shared:1 - ext4 /dev/sda3 rw",
     "root device disagrees with the mount table"),
    ("22 1 8:2 / / rw,relatime,idmapped shared:1 - ext4 /dev/sda2 rw", "idmapped"),
])
def test_mount_policy_refuses_unexpected_root_mount(monkeypatch, root_line, reason):
    monkeypatch.setitem(globals(), "ROOT_LINE", root_line)
    with pytest.raises(binding.BindingError, match=reason):
        walk([selfbind(30, 22, "/srv/jarvis/data")], {"/srv/jarvis/data": "30"})


def test_same_as_root_keeps_its_strict_meaning():
    with pytest.raises(binding.BindingError, match="unexpected directory owner or mount"):
        walk([selfbind(30, 22, "/srv/jarvis/data")], {"/srv/jarvis/data": "30"},
             policy=binding.SAME_AS_ROOT)


@pytest.mark.parametrize("policy", ["", "same-device-or-self-bind", None, binding.SELF_BIND + " "])
def test_unknown_mount_policy_is_refused(policy, monkeypatch):
    with pytest.raises(binding.BindingError, match="unknown mount policy"):
        binding.MountWalk(policy, "22", FakeStat())
    monkeypatch.setattr(binding.sys, "platform", "linux")
    with pytest.raises(binding.BindingError, match="unknown mount policy"):
        with binding.pin_directory(Path("/srv/jarvis/data"), mount_policy=policy):
            pass


@pytest.mark.parametrize("text", [
    "",
    ROOT_LINE,  # no trailing newline
    ROOT_LINE.replace(" - ", " ") + "\n",  # no separator
    ROOT_LINE.replace("8:2", "8-2") + "\n",
    ROOT_LINE.replace("22 1", "x 1") + "\n",
    ROOT_LINE + "\n" + ROOT_LINE + "\n",  # duplicate mount ID
    ROOT_LINE + "\n\n",  # empty line
    ROOT_LINE.replace("/ /", "/ relative", 1) + "\n",
    ROOT_LINE.replace("/ /", "/a\\x /a\\x", 1) + "\n",  # bad escape
    ROOT_LINE.replace("/ /", "/a/../b /a/../b", 1) + "\n",  # noncanonical
    ROOT_LINE.replace(" rw,errors", "  rw,errors") + "\n",  # empty field
    ROOT_LINE + " extra\n",  # trailing field after super options
])
def test_malformed_mountinfo_refuses(text):
    with pytest.raises(binding.BindingError):
        binding.parse_mountinfo(text)


def test_malformed_or_unreadable_mountinfo_refuses_the_walk():
    for table in (lambda: binding.parse_mountinfo("garbage\n"),
                  lambda: (_ for _ in ()).throw(OSError("unreadable")),
                  lambda: (_ for _ in ()).throw(ValueError("odd"))):
        walker = binding.MountWalk(binding.SELF_BIND, "22", FakeStat(), table=table)
        with pytest.raises(binding.BindingError):
            walker.admit("30", FakeStat(), Path("/srv"))


def test_read_mountinfo_refuses_unreadable_table(monkeypatch, tmp_path):
    monkeypatch.setattr(binding, "MOUNTINFO", str(tmp_path / "absent"))
    with pytest.raises(binding.BindingError, match="cannot read mount table"):
        binding.read_mountinfo()
    big = tmp_path / "big"
    big.write_bytes(b"x" * 33)
    monkeypatch.setattr(binding, "MOUNTINFO", str(big))
    monkeypatch.setattr(binding, "MOUNTINFO_LIMIT", 32)
    with pytest.raises(binding.BindingError, match="oversized"):
        binding.read_mountinfo()


def test_mountinfo_octal_escapes_are_decoded():
    path = "/srv/jarvis data"
    line = selfbind(30, 22, "/srv/jarvis\\040data")
    entry = binding.parse_mountinfo(f"{ROOT_LINE}\n{line}\n")["30"]
    assert entry.root == entry.mountpoint == path


NSFS_LINE = "40 25 0:4 mnt:[4026532497] /run/snapd/ns/lxd.mnt rw - nsfs nsfs rw"
DELETED_LINE = ("41 22 8:2 /srv/jarvis/data//deleted /srv/jarvis/data rw,relatime shared:9 "
                "- ext4 /dev/sda2 rw")


def test_nsfs_and_deleted_roots_parse_as_never_matching_entries():
    entries = binding.parse_mountinfo(f"{ROOT_LINE}\n{NSFS_LINE}\n{DELETED_LINE}\n")
    assert entries["40"].root is None and entries["41"].root is None
    assert entries["22"].root == "/"


@pytest.mark.parametrize("line, observed", [
    (NSFS_LINE.replace("/run/snapd/ns/lxd.mnt", "/srv/jarvis/data").replace("0:4", "8:2"), "40"),
    (DELETED_LINE, "41"),
], ids=["nsfs-root", "deleted-root"])
def test_component_on_nsfs_or_deleted_root_is_refused(line, observed):
    with pytest.raises(binding.BindingError, match="not an identity self-bind"):
        walk([line], {"/srv/jarvis/data": observed})


@pytest.mark.parametrize("field", [
    "mnt:[12a]", "MNT:[1]", "mnt:[]", "/a\\x//deleted", "relative//deleted", "/a/../b//deleted",
])
def test_root_tolerance_keeps_other_parse_rules_strict(field):
    line = f"40 22 8:2 {field} /srv/x rw - ext4 /dev/sda2 rw"
    with pytest.raises(binding.BindingError):
        binding.parse_mountinfo(f"{ROOT_LINE}\n{line}\n")


@pytest.mark.skipif(sys.platform != "linux", reason="Linux-only: real /proc/self/mountinfo")
def test_real_host_mountinfo_parses():
    entries = binding.read_mountinfo()
    assert entries and any(entry.mountpoint == "/" for entry in entries.values())


@pytest.mark.skipif(sys.platform != "linux", reason="Linux-only: real pin_directory and ACL")
def test_real_pin_directory_refuses_directory_with_posix_acl(tmp_path, monkeypatch):
    import struct
    target = tmp_path / "acl"
    target.mkdir()
    entries = [(0x01, 7, 0xFFFFFFFF), (0x02, 5, os.getuid()), (0x04, 5, 0xFFFFFFFF),
               (0x10, 5, 0xFFFFFFFF), (0x20, 5, 0xFFFFFFFF)]
    value = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *e) for e in entries)
    try:
        os.setxattr(target, "system.posix_acl_access", value)
    except OSError as exc:
        pytest.skip(f"filesystem does not accept POSIX ACLs: {exc}")
    real_fstat = os.fstat

    class RootOwned:
        # Emulate root ownership, non-writable modes and a single mount so an
        # unprivileged walk reaches the ACL check; the ACL and xattr calls are real.
        def __init__(self, result):
            self._result = result
            self.st_uid = 0
            self.st_mode = result.st_mode & ~0o022

        def __getattr__(self, name):
            return getattr(self._result, name)

    monkeypatch.setattr(binding.os, "fstat", lambda fd: RootOwned(real_fstat(fd)))
    monkeypatch.setattr(binding, "writable", lambda path: False)
    monkeypatch.setattr(binding, "mount_id", lambda fd: "1")
    with pytest.raises(binding.BindingError, match="POSIX ACL present"):
        with binding.pin_directory(target):
            pass


# --- POSIX ACL refusal (owner decision B+ACL, 2026-12-08) ---

def fake_xattrs(monkeypatch, names=(), values=None, list_error=None, get_error=None):
    values = values or {}

    def listxattr(fd):
        if list_error:
            raise list_error
        return list(names)

    def getxattr(fd, name):
        if get_error:
            raise get_error
        if name in values:
            return values[name]
        raise OSError(errno.ENODATA, "no data")

    monkeypatch.setattr(binding.os, "listxattr", listxattr, raising=False)
    monkeypatch.setattr(binding.os, "getxattr", getxattr, raising=False)


def test_no_posix_acl_is_accepted(monkeypatch):
    fake_xattrs(monkeypatch, names=["security.selinux", "user.note"])
    binding.refuse_posix_acl(3, "/srv/jarvis/data")


@pytest.mark.parametrize("kwargs, reason", [
    (dict(names=["system.posix_acl_access"]), "POSIX ACL present"),
    (dict(names=["system.posix_acl_default"]), "POSIX ACL present"),
    (dict(values={"system.posix_acl_access": b"\x02\x00\x00\x00"}), "POSIX ACL present"),
    (dict(values={"system.posix_acl_default": b"\x02\x00\x00\x00"}), "POSIX ACL present"),
    (dict(list_error=OSError(errno.EACCES, "denied")), "cannot list extended attributes"),
    (dict(get_error=OSError(errno.EOPNOTSUPP, "unsupported")), "cannot verify POSIX ACL absence"),
])
def test_posix_acl_is_refused(monkeypatch, kwargs, reason):
    fake_xattrs(monkeypatch, **kwargs)
    with pytest.raises(binding.BindingError, match=reason):
        binding.refuse_posix_acl(3, "/srv/jarvis/data")


def test_missing_xattr_support_refuses(monkeypatch):
    monkeypatch.delattr(binding.os, "listxattr", raising=False)
    monkeypatch.delattr(binding.os, "getxattr", raising=False)
    with pytest.raises(binding.BindingError, match="POSIX ACL check unavailable"):
        binding.refuse_posix_acl(3, "/srv/jarvis/data")


def test_checked_open_refuses_a_file_with_posix_acl(tmp_path, monkeypatch):
    (tmp_path / "f").write_bytes(b"x")
    directory = TestDirectory(tmp_path)
    monkeypatch.setattr(TestDirectory, "check_acl", binding.Directory.check_acl)
    fake_xattrs(monkeypatch, names=["system.posix_acl_access"])
    with pytest.raises(binding.BindingError, match="POSIX ACL present"):
        directory.checked_open("f", uid=0, gid=0, mode=0o600)
    fake_xattrs(monkeypatch)
    os.close(directory.checked_open("f", uid=0, gid=0, mode=0o600))


@pytest.mark.skipif(sys.platform != "linux", reason="Linux-only: real xattr/ACL kernel behaviour")
def test_real_posix_acl_on_linux(tmp_path):
    import struct
    target = tmp_path / "f"
    target.write_bytes(b"x")
    fd = os.open(target, os.O_RDONLY)
    try:
        binding.refuse_posix_acl(fd, target)
        # USER_OBJ, USER(uid), GROUP_OBJ, MASK, OTHER
        entries = [(0x01, 6, 0xFFFFFFFF), (0x02, 4, os.getuid()), (0x04, 4, 0xFFFFFFFF),
                   (0x10, 4, 0xFFFFFFFF), (0x20, 4, 0xFFFFFFFF)]
        value = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *e) for e in entries)
        try:
            os.setxattr(target, "system.posix_acl_access", value)
        except OSError as exc:
            pytest.skip(f"filesystem does not accept POSIX ACLs: {exc}")
        with pytest.raises(binding.BindingError, match="POSIX ACL present"):
            binding.refuse_posix_acl(fd, target)
    finally:
        os.close(fd)

