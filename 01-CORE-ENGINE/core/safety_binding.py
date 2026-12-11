"""CP-07/08 fixed-anchor binding and descriptor-relative filesystem checks."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import posixpath
import re
import secrets
import stat
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from uuid import uuid4

ANCHOR = Path("/etc/jarvis")
MANIFEST = "safety-manifest.json"
HALT = "HALT"
SIDECARS = ("-wal", "-shm", "-journal")
ID_PATTERN = re.compile(r"[0-9a-f]{32}")
MAX_EPOCH = (1 << 63) - 1
MANIFEST_FIELDS = ("protocol_version", "installation_id", "db", "witness", "halt",
                   "daemon_uid", "store_gid", "mount_policy")
# Layout v2 (CONTRACT-B6-R1 WP-A): protocol 1 plus reader_uid, in this exact
# order. Protocol 1 stays the legacy/test/Windows layout, unchanged.
MANIFEST_FIELDS_V2 = ("protocol_version", "installation_id", "db", "witness", "halt",
                      "daemon_uid", "store_gid", "reader_uid", "mount_policy")
MANIFEST_FIELDS_BY_PROTOCOL = MappingProxyType({1: MANIFEST_FIELDS, 2: MANIFEST_FIELDS_V2})
# Protocol-2 store directory mode: root:store_gid, others search-only (the
# reader only stat()s registered names and never opens the store). Council
# CQ-1 APPROVED 0o1771 with conditions; this is the one place it is defined.
STORE_MODE_V2 = 0o1771
STORE_MODE = MappingProxyType({1: 0o1770, 2: STORE_MODE_V2})
WITNESS_FIELDS = ("protocol_version", "installation_id", "epoch", "state")
# Exact manifest mount policies. There is no default and no fallback between
# them. SAME_AS_ROOT keeps its original strict meaning: every component of a
# pinned directory walk is on the mount of "/". SELF_BIND additionally admits
# a component on a different mount only when /proc/self/mountinfo, looked up by
# the mnt_id of the component's descriptor, proves an identity self-bind of the
# same filesystem (what systemd ReadWritePaths= creates under
# ProtectSystem=strict). The fixed anchor /etc/jarvis is always pinned with
# SAME_AS_ROOT, because it is read before the manifest names a policy.
SAME_AS_ROOT = "same-as-root"
SELF_BIND = "same-as-root-or-identity-self-bind"
MOUNT_POLICIES = frozenset({SAME_AS_ROOT, SELF_BIND})
MOUNTINFO = "/proc/self/mountinfo"
MOUNTINFO_LIMIT = 8 << 20
POSIX_ACL_XATTRS = ("system.posix_acl_access", "system.posix_acl_default")
_MOUNTINFO_ESCAPE = re.compile(r"\\([0-7]{3})")
_DEVICE = re.compile(r"([0-9]+):([0-9]+)")


class BindingError(RuntimeError):
    """The configured safety state could not be authenticated."""


def canonical(record):
    return (json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def read_record(raw, fields):
    record = json.loads(raw.decode("ascii"))
    if type(record) is not dict or set(record) != set(fields):
        raise BindingError("unexpected record fields")
    if raw != canonical({key: record[key] for key in fields}):
        raise BindingError("noncanonical record")
    return record


def identity(info):
    return info.st_dev, info.st_ino


def mount_id(fd):
    with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as info:
        for line in info:
            if line.startswith("mnt_id:"):
                return line.split()[1]
    raise BindingError("cannot determine mount identity")


def refuse_posix_acl(fd, label):
    """Refuse a file or directory that carries any POSIX ACL (fail-closed).

    Without xattr support (no os.listxattr/os.getxattr, as on Windows) the
    absence of an ACL cannot be shown, so the object is refused. Any error
    other than ENODATA for an ACL attribute, including EOPNOTSUPP, refuses.
    """
    listxattr = getattr(os, "listxattr", None)
    getxattr = getattr(os, "getxattr", None)
    if listxattr is None or getxattr is None:
        raise BindingError(f"POSIX ACL check unavailable: {label}")
    try:
        names = listxattr(fd)
    except OSError as exc:
        raise BindingError(f"cannot list extended attributes: {label}") from exc
    if any(name in POSIX_ACL_XATTRS for name in names):
        raise BindingError(f"POSIX ACL present: {label}")
    for name in POSIX_ACL_XATTRS:
        try:
            getxattr(fd, name)
        except OSError as exc:
            if exc.errno == errno.ENODATA:
                continue
            raise BindingError(f"cannot verify POSIX ACL absence: {label}") from exc
        raise BindingError(f"POSIX ACL present: {label}")


@dataclass(frozen=True)
class MountEntry:
    """One parsed /proc/self/mountinfo line."""
    mount_id: str
    parent_id: str
    device: tuple
    root: object  # decoded path, or None for nsfs/deleted roots (never accepted)
    mountpoint: str
    options: str
    optional: tuple
    fstype: str
    super_options: str

    def idmapped(self):
        return any("idmap" in field for field in
                   (self.options, self.super_options, self.fstype, *self.optional))


def _mountinfo_path(field):
    if "\\" in _MOUNTINFO_ESCAPE.sub("", field):
        raise BindingError("malformed mount table path escape")
    value = _MOUNTINFO_ESCAPE.sub(lambda match: chr(int(match.group(1), 8)), field)
    if (not value.startswith("/") or "\x00" in value
            or value != posixpath.normpath(value) or value.startswith("//")):
        raise BindingError("noncanonical mount table path")
    return value


_NSFS_ROOT = re.compile(r"[a-z_]+:\[[0-9]+\]")
_DELETED_SUFFIX = "//deleted"


def _mountinfo_root(field):
    """Return the decoded root path, or None for a well-formed root that is
    not a reachable filesystem path: an nsfs root such as ``mnt:[4026532497]``
    (snapd, docker, ip netns) or a deleted root ending ``//deleted``. Such an
    entry stays in the table but can never satisfy the identity-self-bind
    acceptance (None never equals "/" or a mountpoint)."""
    if _NSFS_ROOT.fullmatch(field):
        return None
    if field.endswith(_DELETED_SUFFIX):
        _mountinfo_path(field[:-len(_DELETED_SUFFIX)])
        return None
    return _mountinfo_path(field)


def parse_mountinfo(text):
    """Parse mountinfo strictly. Any malformed line refuses the whole table."""
    if type(text) is not str or not text.endswith("\n"):
        raise BindingError("malformed mount table")
    entries = {}
    for line in text[:-1].split("\n"):
        fields = line.split(" ")
        try:
            separator = fields.index("-", 6)
        except ValueError:
            raise BindingError("malformed mount table line") from None
        if (len(fields) != separator + 4 or not fields[0].isdigit()
                or not fields[1].isdigit() or not all(fields)
                or not all(field.isascii() for field in (fields[0], fields[1], fields[2]))):
            raise BindingError("malformed mount table line")
        device = _DEVICE.fullmatch(fields[2])
        if device is None:
            raise BindingError("malformed mount table device")
        entry = MountEntry(
            fields[0], fields[1], (int(device.group(1)), int(device.group(2))),
            _mountinfo_root(fields[3]), _mountinfo_path(fields[4]), fields[5],
            tuple(fields[6:separator]), fields[separator + 1], fields[separator + 3],
        )
        if entry.mount_id in entries:
            raise BindingError("duplicate mount ID in mount table")
        entries[entry.mount_id] = entry
    return entries


def read_mountinfo():
    try:
        with open(MOUNTINFO, "rb") as handle:
            raw = handle.read(MOUNTINFO_LIMIT + 1)
    except OSError as exc:
        raise BindingError("cannot read mount table") from exc
    if len(raw) > MOUNTINFO_LIMIT:
        raise BindingError("oversized mount table")
    return parse_mountinfo(raw.decode("utf-8", "surrogateescape"))


def linux_makedev(major, minor):
    """glibc gnu_dev_makedev, so the check is testable off Linux."""
    return (((major & 0xFFFFF000) << 32) | ((major & 0xFFF) << 8)
            | ((minor & 0xFFFFFF00) << 12) | (minor & 0xFF))


class MountWalk:
    """Per-walk mount admission under one exact manifest mount policy.

    Starts at the descriptor of "/" (mnt_id ``root_mount``, fstat
    ``root_info``). ``admit`` is called for every component in walk order with
    the mnt_id read from that component's descriptor (fdinfo, never a path
    lookup) and its fstat. ``mount`` is the mnt_id of the last admitted
    component, which the pinned Directory keeps as its own mount.
    """

    def __init__(self, policy, root_mount, root_info, table=read_mountinfo):
        if type(policy) is not str or policy not in MOUNT_POLICIES:
            raise BindingError("unknown mount policy")
        self.policy, self.root_mount, self.root_info = policy, root_mount, root_info
        self.mount, self._table, self._entries = root_mount, table, None

    def admit(self, observed, info, current):
        if observed == self.mount:
            return
        if self.policy != SELF_BIND:
            raise BindingError(f"unexpected directory owner or mount: {current}")
        self.check_identity_self_bind(observed, info, current)
        self.mount = observed

    def entries(self):
        if self._entries is None:
            try:
                self._entries = self._table()
            except BindingError:
                raise
            except Exception as exc:
                raise BindingError("cannot read mount table") from exc
        return self._entries

    def check_identity_self_bind(self, observed, info, current):
        where = current.as_posix() if hasattr(current, "as_posix") else str(current)

        def refuse(reason):
            raise BindingError(f"rejected mount at {where}: {reason}")

        entries = self.entries()
        root, entry = entries.get(self.root_mount), entries.get(observed)
        if root is None or entry is None:
            refuse("mount ID absent from mount table")
        if root.root != "/" or root.mountpoint != "/":
            refuse("root mount is not the filesystem root")
        if root.idmapped() or entry.idmapped():
            refuse("idmapped mount")
        if linux_makedev(*root.device) != self.root_info.st_dev:
            refuse("root device disagrees with the mount table")
        if entry.device != root.device or info.st_dev != self.root_info.st_dev:
            refuse("different device from /")
        if entry.root is None or entry.root != entry.mountpoint:
            refuse("not an identity self-bind")
        if entry.mountpoint != where:
            refuse("mount does not start at this component")


def store_mode_for(protocol):
    """Exact store directory mode of a manifest protocol; unknown refuses."""
    if type(protocol) is not int or protocol not in STORE_MODE:
        raise BindingError("unknown safety layout protocol")
    return STORE_MODE[protocol]


def writable(path):
    if os.access in os.supports_effective_ids:
        return os.access(path, os.W_OK, effective_ids=True)
    return os.access(path, os.W_OK)


class Directory:
    def __init__(self, path, fd, mount):
        self.path, self.fd, self.mount = path, fd, mount

    def verify(self):
        current = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if (identity(os.fstat(current)) != identity(os.fstat(self.fd))
                    or mount_id(current) != self.mount):
                raise BindingError(f"directory replaced: {self.path}")
        finally:
            os.close(current)

    def stat(self, name):
        return os.stat(name, dir_fd=self.fd, follow_symlinks=False)

    def open(self, name, flags, mode=0o600):
        fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     mode, dir_fd=self.fd)
        try:
            if mount_id(fd) != self.mount:
                raise BindingError(f"unexpected file mount: {name}")
            return fd
        except BaseException:
            os.close(fd)
            raise

    def replace(self, source, target):
        os.replace(source, target, src_dir_fd=self.fd, dst_dir_fd=self.fd)

    def unlink(self, name):
        os.unlink(name, dir_fd=self.fd)

    def sync(self):
        os.fsync(self.fd)

    def checked_open(self, name, *, uid, gid, mode):
        expected = self.stat(name)
        policy = (uid, gid, mode)
        self.check_file(expected, name, policy)
        fd = self.open(name, os.O_RDONLY)
        try:
            opened = os.fstat(fd)
            self.check_file(opened, name, policy)
            self.check_acl(fd, name)
            if identity(opened) != identity(expected):
                raise BindingError(f"file replaced before open: {name}")
            return fd
        except BaseException:
            os.close(fd)
            raise

    def check_file(self, info, name, policy):
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != policy):
            raise BindingError(f"unexpected owner, mode or alias: {self.path / name}")

    def check_acl(self, fd, name):
        refuse_posix_acl(fd, self.path / name)

    def regular(self, name, **policy):
        fd = self.checked_open(name, **policy)
        try:
            return os.fstat(fd)
        finally:
            os.close(fd)

    def read(self, name, limit, **policy):
        with os.fdopen(self.checked_open(name, **policy), "rb") as handle:
            expected = os.fstat(handle.fileno())
            raw = handle.read(limit + 1)
            if len(raw) > limit:
                raise BindingError(f"oversized record: {name}")
            after = os.fstat(handle.fileno())
            observed = self.stat(name)
            fields = ("st_dev", "st_ino", "st_mode", "st_nlink", "st_uid", "st_gid",
                      "st_size", "st_mtime_ns")
            # Windows can expose creation time on the pathname and change time
            # on the descriptor. Compare change timestamps on the same handle.
            if (after.st_ctime_ns != expected.st_ctime_ns
                    or any(getattr(info, field) != getattr(expected, field)
                           for info in (after, observed) for field in fields)):
                raise BindingError(f"file changed during read: {name}")
        self.verify()
        return raw

    @staticmethod
    def set_policy(fd, uid, gid, mode):
        info = os.fstat(fd)
        if (info.st_uid, info.st_gid) != (uid, gid):
            os.fchown(fd, uid, gid)
        os.fchmod(fd, mode)

    def publish(self, name, raw, *, uid, gid, mode, before_replace):
        temporary = f".{name}.{uuid4().hex}.tmp"
        fd = self.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        try:
            with os.fdopen(fd, "wb") as handle:
                self.set_policy(handle.fileno(), uid, gid, mode)
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            self.verify()
            before_replace()
            self.replace(temporary, name)
            self.sync()
            if self.read(name, len(raw), uid=uid, gid=gid, mode=mode) != raw:
                raise BindingError(f"publication read-back disagrees: {name}")
        finally:
            try:
                self.unlink(temporary)
            except FileNotFoundError:
                pass


@contextmanager
def pin_directory(path, *, writable_group=None, private=False, mount_policy=SAME_AS_ROOT,
                  store_mode=STORE_MODE[1]):
    if type(store_mode) is not int or store_mode not in STORE_MODE.values():
        raise BindingError("unknown safety store mode")
    if sys.platform != "linux":
        raise BindingError("Linux descriptor and mount checks unavailable")
    if type(mount_policy) is not str or mount_policy not in MOUNT_POLICIES:
        raise BindingError("unknown mount policy")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(path.anchor, flags)
    try:
        walk = MountWalk(mount_policy, mount_id(fd), os.fstat(fd))
        current = Path(path.anchor)
        for part in (*path.parts[1:], None):
            info = os.fstat(fd)
            mode = stat.S_IMODE(info.st_mode)
            if info.st_uid != 0:
                raise BindingError(f"unexpected directory owner or mount: {current}")
            walk.admit(mount_id(fd), info, current)
            refuse_posix_acl(fd, current)
            if current == path and writable_group is not None:
                if info.st_gid != writable_group or mode != store_mode:
                    raise BindingError(f"expected root-owned sticky safety store: {current}")
            elif ((mode & 0o022) or (os.geteuid() != 0 and writable(current))
                  or (current == path and private and (info.st_gid != 0 or mode != 0o700))):
                raise BindingError(f"unverified or replaceable directory: {current}")
            if part is not None:
                child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child
                current /= part
        # Each pinned directory keeps its OWN observed mnt_id (equal to the
        # root's under SAME_AS_ROOT) for verify(), open() and the SQLite
        # descriptor check in core/safety.py.
        directory = Directory(path, fd, walk.mount)
        directory.verify()
        yield directory
        directory.verify()
    finally:
        os.close(fd)


def _absolute(value):
    if type(value) is not str:
        raise BindingError("path must be a string")
    path = Path(value)
    if (not path.is_absolute() or str(path) != value or ".." in path.parts
            or value.startswith("//") or "\x00" in value):
        raise BindingError(f"noncanonical bound path: {value!r}")
    return path


@dataclass(frozen=True)
class SafetyBinding:
    manifest: Path
    db: Path
    witness: Path
    halt: Path
    installation_id: str
    uid: int
    gid: int
    digest: str
    mount_policy: str
    protocol: int = 1
    reader_uid: int | None = None

    def anchor(self):
        return pin_directory(self.manifest.parent)

    def store(self):
        store_mode = store_mode_for(self.protocol)
        if self.protocol == 1:
            # Exactly the pre-layout-v2 call (pin_directory's default store
            # mode is STORE_MODE[1]).
            return pin_directory(self.db.parent, writable_group=self.gid,
                                 mount_policy=self.mount_policy)
        return pin_directory(self.db.parent, writable_group=self.gid,
                             mount_policy=self.mount_policy, store_mode=store_mode)

    def require_daemon(self):
        if sys.platform != "linux":
            raise BindingError("Linux daemon identity checks unavailable")
        if os.getresuid() != (self.uid,) * 3 or os.getresgid() != (self.gid,) * 3:
            raise BindingError("runtime UID or primary GID differs from the manifest")
        expected = {"CapEff", "CapPrm", "CapAmb"}
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                key, _, value = line.partition(":")
                if key in expected:
                    if int(value, 16):
                        raise BindingError("daemon has Linux capabilities")
                    expected.remove(key)
        if expected:
            raise BindingError("daemon capabilities could not be verified")

    def require_reader(self):
        """Protocol-2 reader role: this process is exactly reader_uid, holds
        no store group (primary, saved or supplementary) and no capability.
        The reader never opens the store; it only stats registered names."""
        if sys.platform != "linux":
            raise BindingError("Linux reader identity checks unavailable")
        if (type(self.protocol) is not int or self.protocol != 2
                or type(self.reader_uid) is not int or self.reader_uid <= 0):
            raise BindingError("reader role requires protocol 2")
        if os.getresuid() != (self.reader_uid,) * 3:
            raise BindingError("runtime UID differs from the manifest reader")
        if self.gid in os.getresgid() or self.gid in os.getgroups():
            raise BindingError("reader holds the safety store group")
        expected = {"CapEff", "CapPrm", "CapAmb"}
        with open(_proc_self_status(), encoding="ascii") as status:
            for line in status:
                key, _, value = line.partition(":")
                if key in expected:
                    if int(value, 16):
                        raise BindingError("reader has Linux capabilities")
                    expected.remove(key)
        if expected:
            raise BindingError("reader capabilities could not be verified")

    def halt_present(self):
        with self.anchor() as directory:
            return verified_flag(directory, self.halt.name)

    def read_witness(self, directory):
        raw = directory.read(self.witness.name, 256, uid=self.uid, gid=self.gid, mode=0o640)
        return self.parse_witness(raw)

    def parse_witness(self, raw):
        record = read_record(raw, WITNESS_FIELDS)
        epoch = record["epoch"]
        if (type(record["protocol_version"]) is not int or record["protocol_version"] != 1
                or record["installation_id"] != self.installation_id
                or type(epoch) is not int or not 0 < epoch <= MAX_EPOCH
                or record["state"] not in ("ARMED", "TRIPPED")):
            raise BindingError("invalid or foreign witness")
        return record

    def db_inventory(self, directory):
        info = directory.regular(self.db.name, uid=0, gid=self.gid, mode=0o660)
        sidecars = {}
        for suffix in SIDECARS:
            try:
                sidecar = directory.regular(self.db.name + suffix, uid=self.uid,
                                            gid=self.gid, mode=0o660)
            except FileNotFoundError:
                continue
            if sidecar.st_dev != info.st_dev:
                raise BindingError("SQLite sidecar is on the wrong device")
            sidecars[suffix] = identity(sidecar)
        if "-journal" in sidecars or ("-shm" in sidecars and "-wal" not in sidecars):
            raise BindingError("unexpected SQLite sidecar state")
        directory.verify()
        return info, sidecars


def verified_flag(directory, name):
    try:
        first = directory.stat(name)
    except FileNotFoundError:
        return False
    opened = directory.regular(name, uid=0, gid=0, mode=0o644)
    if identity(first) != identity(opened) or identity(directory.stat(name)) != identity(opened):
        raise BindingError(f"protected flag changed: {name}")
    return True


def _proc_self_status():
    """Capability source for require_reader (a test seam; production path fixed)."""
    return "/proc/self/status"


def _manifest_fields(raw):
    """Exact field list selected by protocol_version, which is read first.

    Only exactly int 1 or int 2 selects its own list. Anything else (absent,
    bool, str, float, other ints) selects the protocol-1 list, whose field
    and policy checks then refuse it: there is no fallback that admits.
    """
    record = json.loads(raw.decode("ascii"))
    version = record.get("protocol_version") if type(record) is dict else None
    if type(version) is int and version in MANIFEST_FIELDS_BY_PROTOCOL:
        return MANIFEST_FIELDS_BY_PROTOCOL[version]
    return MANIFEST_FIELDS


def load_binding():
    """Read the fixed anchor before permitting any SQLite open."""
    with pin_directory(ANCHOR) as directory:
        raw = directory.read(MANIFEST, 4096, uid=0, gid=0, mode=0o644)
        fields = _manifest_fields(raw)
        record = read_record(raw, fields)
    return _manifest_binding(raw, record, fields)


def _manifest_binding(raw, record, fields):
    """Validate a parsed manifest (either protocol) and build its binding."""
    protocol = record["protocol_version"]
    installation_id = record["installation_id"]
    if (type(protocol) is not int or MANIFEST_FIELDS_BY_PROTOCOL.get(protocol) is not fields
            or type(installation_id) is not str or not ID_PATTERN.fullmatch(installation_id)
            or type(record["daemon_uid"]) is not int or record["daemon_uid"] <= 0
            or type(record["store_gid"]) is not int or record["store_gid"] <= 0
            or type(record["mount_policy"]) is not str
            or record["mount_policy"] not in MOUNT_POLICIES):
        raise BindingError("invalid manifest policy")
    reader_uid = None
    if protocol == 2:
        reader_uid = record["reader_uid"]
        if type(reader_uid) is not int or reader_uid <= 0 or reader_uid == record["daemon_uid"]:
            raise BindingError("invalid manifest policy")
    db, witness, halt = (_absolute(record[key]) for key in ("db", "witness", "halt"))
    if (witness != Path(f"{db}.witness") or halt != ANCHOR / HALT
            or db.parent == ANCHOR or ANCHOR in db.parents or db.parent == Path(db.anchor)):
        raise BindingError("manifest paths violate the safety layout")
    return SafetyBinding(ANCHOR / MANIFEST, db, witness, halt, installation_id,
                         record["daemon_uid"], record["store_gid"], hashlib.sha256(raw).hexdigest(),
                         record["mount_policy"], protocol, reader_uid)


def manifest_bytes(*, protocol, db, daemon_uid, store_gid, reader_uid):
    """Protocol-2 manifest bytes for offline prepublication (builds, never writes).

    Fresh installation_id, witness = db + ".witness", halt = the fixed anchor
    HALT, SELF_BIND; validated by the same rules as load_binding().
    """
    if type(protocol) is not int or protocol != 2:
        raise BindingError("manifest_bytes builds protocol 2 only")
    try:
        db = os.fspath(db)
    except TypeError as exc:
        raise BindingError("path must be a string") from exc
    _absolute(db)
    record = dict(zip(MANIFEST_FIELDS_V2, (
        2, secrets.token_hex(16), db, f"{db}.witness", str(ANCHOR / HALT),
        daemon_uid, store_gid, reader_uid, SELF_BIND,
    )))
    try:
        raw = canonical(record)
    except (TypeError, ValueError) as exc:
        raise BindingError("manifest values are not serializable") from exc
    if len(raw) > 4096:
        raise BindingError("oversized manifest")
    fields = _manifest_fields(raw)
    _manifest_binding(raw, read_record(raw, fields), fields)
    return raw
