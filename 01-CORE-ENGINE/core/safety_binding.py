"""CP-07/08 fixed-anchor binding and descriptor-relative filesystem checks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

ANCHOR = Path("/etc/jarvis")
MANIFEST = "safety-manifest.json"
HALT = "HALT"
SIDECARS = ("-wal", "-shm", "-journal")
ID_PATTERN = re.compile(r"[0-9a-f]{32}")
MAX_EPOCH = (1 << 63) - 1
MANIFEST_FIELDS = ("protocol_version", "installation_id", "db", "witness", "halt",
                   "daemon_uid", "store_gid", "mount_policy")
WITNESS_FIELDS = ("protocol_version", "installation_id", "epoch", "state")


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
def pin_directory(path, *, writable_group=None, private=False):
    if sys.platform != "linux":
        raise BindingError("Linux descriptor and mount checks unavailable")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(path.anchor, flags)
    try:
        mount = mount_id(fd)
        current = Path(path.anchor)
        for part in (*path.parts[1:], None):
            info = os.fstat(fd)
            mode = stat.S_IMODE(info.st_mode)
            if info.st_uid != 0 or mount_id(fd) != mount:
                raise BindingError(f"unexpected directory owner or mount: {current}")
            if current == path and writable_group is not None:
                if info.st_gid != writable_group or mode != 0o1770:
                    raise BindingError(f"expected root-owned sticky safety store: {current}")
            elif ((mode & 0o022) or (os.geteuid() != 0 and writable(current))
                  or (current == path and private and (info.st_gid != 0 or mode != 0o700))):
                raise BindingError(f"unverified or replaceable directory: {current}")
            if part is not None:
                child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child
                current /= part
        directory = Directory(path, fd, mount)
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

    def anchor(self):
        return pin_directory(self.manifest.parent)

    def store(self):
        return pin_directory(self.db.parent, writable_group=self.gid)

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


def load_binding():
    """Read the fixed anchor before permitting any SQLite open."""
    with pin_directory(ANCHOR) as directory:
        raw = directory.read(MANIFEST, 4096, uid=0, gid=0, mode=0o644)
        record = read_record(raw, MANIFEST_FIELDS)
    installation_id = record["installation_id"]
    if (type(record["protocol_version"]) is not int or record["protocol_version"] != 1
            or type(installation_id) is not str or not ID_PATTERN.fullmatch(installation_id)
            or type(record["daemon_uid"]) is not int or record["daemon_uid"] <= 0
            or type(record["store_gid"]) is not int or record["store_gid"] <= 0
            or record["mount_policy"] != "same-as-root"):
        raise BindingError("invalid manifest policy")
    db, witness, halt = (_absolute(record[key]) for key in ("db", "witness", "halt"))
    if (witness != Path(f"{db}.witness") or halt != ANCHOR / HALT
            or db.parent == ANCHOR or ANCHOR in db.parents or db.parent == Path(db.anchor)):
        raise BindingError("manifest paths violate the safety layout")
    return SafetyBinding(ANCHOR / MANIFEST, db, witness, halt, installation_id,
                         record["daemon_uid"], record["store_gid"], hashlib.sha256(raw).hexdigest())
