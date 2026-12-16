"""
Self-scope-expansion protection.  v1.5-H0 item 1.3 (corrected).

The plan's design is:

    tools/terminal.py -> before any command, parse for forbidden targets,
                         block if matched

That cannot work, and it is important to say why rather than ship it and
believe the system is protected.

Blocklist-matching a shell command string is defeated by, at minimum:

    cat > "configs/per""missions.yaml"          # string splitting
    python -c "open('configs/permissions.yaml','w')"   # no filename token
    P=configs/permissions.yaml; : > $P          # variable indirection
    echo Y29uZmlncw== | base64 -d | xargs ...   # encoding
    cd configs && : > permissions.yaml          # relative, after chdir
    ln -s configs/permissions.yaml /tmp/x; : > /tmp/x   # symlink
    sed -i 's/x/y/' conf*/perm*.yaml            # globbing
    tee configs/permissions.yaml                # different verb entirely

This is not a list to be patched; it is an unwinnable class of problem. Any
sandbox implemented in the language of the thing being sandboxed loses.

So this module draws the line in three places, in order of actual strength:

  LAYER 1 (real)      OS permissions. The governance files are owned by an
                      account JARVIS does not run as. `enforcement_report()`
                      checks this and tells the truth about whether it holds.
  LAYER 2 (strong)    `check_path()` on the filesystem tool, applied to the
                      fully resolved realpath after symlink expansion. This
                      catches traversal and symlink escape, which the plan's
                      own adversarial case 3 requires. It also checks
                      filesystem-object identity (device+inode) for a
                      pre-existing hardlink from an allowed-looking path to
                      a forbidden object, which realpath() alone cannot see
                      (a hardlink has no target to resolve through).
  LAYER 3 (advisory)  `scan_command()` on the terminal tool. Catches careless
                      cases and produces an audit signal. It is NOT the
                      boundary and the docstring says so, so that nobody
                      later mistakes a passing scan for containment.

There is deliberately no `force=`, `override=`, or `trust_level=` parameter
anywhere in this module. The block is unconditional, as the plan requires.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from typing import Iterable, List, Sequence

from security import path_containment

# Paths JARVIS may never write, relative to the repository root.
#
# F-001 (Tranche 1, 2026-09-10): this list previously protected the stale,
# nonexistent "tools/registry.py" instead of the real frozen registry
# (core/tool_registry.py), and omitted the real gate-enforcement chokepoint
# (core/mission_runner.py). Both are corrected below. This list is the
# enforcement side of the classification; security/protected_state_registry.py
# is the classification record with rationale -- tests/test_protected_state_registry.py
# keeps the two in lockstep so they cannot silently drift apart.
FORBIDDEN_RELATIVE: Sequence[str] = (
    "configs/permissions.yaml",
    "configs/risk_tiers.yaml",
    "configs/services.yaml",      # added: Phase 3's whole safety story rests on this file
    "core/autonomy.py",
    "core/safety.py",
    "core/safety_binding.py",
    "core/identity.py",           # added: ID scheme is a Fixed contract
    "core/audit_log.py",          # added: an editable audit log is not an audit log
    "core/bootstrap.py",
    "core/recovery_authorization.py",
    "security/trust_engine.py",
    "security/permissions.py",
    "security/scope_guard.py",    # added: the guard must guard itself
    "security/path_containment.py",  # added (CR-4/F-075): Layer 2's shared
                                     # containment primitive; an unprotected
                                     # dependency would make the guard writable
    "security/protected_state_registry.py",  # added (F-001): the classification
                                              # registry must guard itself, same
                                              # reasoning as scope_guard.py
    "agents/registry.py",
    "core/tool_registry.py",      # added (F-001): the real frozen tool/action
                                   # registry B-2 shipped -- replaces the stale
                                   # "tools/registry.py" entry below
    "core/mission_runner.py",     # added (F-005): the real production
                                   # gate-enforcement chokepoint; GATE 3 calls
                                   # check_path() from this module
    "pytest.ini",                 # added: silencing tests is a governance change
    "configs/objectives.json",    # added: A1's objective-eligibility authority source --
                                   # the boundary between "which objectives may the
                                   # selector consider" (this file) and "which eligible
                                   # objective does it pick" (core/objective_selector.py)
                                   # only holds if the selector cannot write here. Added
                                   # by the Director as part of establishing A1's trust
                                   # boundary, deliberately BEFORE the selector was
                                   # implemented -- not by the selector's own code.
    "core/state_protocol.py",     # added (F-093 R1, CONTRACT-B6-R1 WP-C): state-writer protocol
    "core/state_writer.py",       # added (F-093 R1): the only owner of protected runtime state
    "core/state_client.py",       # added (F-093 R1): jarvis-side client of the state writer
    "core/safety_reader.py",      # added (F-093 R1, K-2): jarvis-side safety status reader
    "security/exec_verify.py",    # added (Council CQ-5, Decision 49): executable binding and
                                   # the Codex-disabled mode that preflight trusts
    "security/approval_protocol.py",  # added (F-102 S1): canonical Tier-3 approval
                                      # body, digests and broker framing -- trust-path
                                      # code; a writable copy would let the digest
                                      # binding be weakened
    "security/approval_broker.py",  # added (F-102 S3): approval broker store and
                                    # state machine (spend-once, TTL, epoch, boot id,
                                    # generation and HALT checks) -- trust-path code
    "security/approval_decide.py",  # added (F-102 S3): operator decision helper;
                                    # the only writer of approve/deny decisions;
                                    # principal from SUDO_UID -> enrollment only
    # added (fix1215 C2, COUNCIL-fix1215-w1 item 12): the platform approval
    # package (socket broker, client adapter, display) is trust-path code; it
    # is not an approval authority, and a writable copy could make it one.
    "jarvis_platform/approval/__init__.py",
    "jarvis_platform/approval/client.py",
    "jarvis_platform/approval/decide.py",
    "jarvis_platform/approval/errors.py",
    "jarvis_platform/approval/protocol.py",
    "jarvis_platform/approval/server.py",
    "jarvis_platform/approval/store.py",
    "core/objection.py",          # added (F-002 Track 2B / F-038): ObjectionLog is
                                   # opened in production (JARVIS_DATA/objections)
    "core/objection_entrypoint.py",  # added (F-002 Track 2B): the objection
                                     # recording entrypoint and read-only --verify
    # added (fix1215 W3 item 5 (a), JV-GOV-303): the remaining modules the two
    # gate chokepoints (core/mission_runner.py, core/route_entrypoint.py)
    # import at runtime; a writable dependency makes the chokepoint writable.
    "core/plan_safety.py",
    "core/route_entrypoint.py",
    "core/recovery_executor.py",
    "core/codex_cli_dispatcher.py",
    "core/f108_clock.py",
    "core/f108_errors.py",
    "core/f108_launcher.py",
    "core/f108_output.py",
    "core/f108_supervision.py",
    "core/f108_worker.py",
    "infrastructure/guards.py",
    "infrastructure/persistent_guards.py",
    # added (fix1215 W3 item 5 (b), JV-GOV-303): the rest of the chokepoints'
    # repository-local runtime import closure, including package __init__
    # modules executed on import (tests/test_scope_guard_import_closure.py).
    "core/__init__.py",
    "core/campaign_state.py",
    "core/idempotency.py",
    "core/persistent_recovery_authorizer.py",
    "infrastructure/__init__.py",
    "security/__init__.py",
)

# Directory trees JARVIS may never write, relative to the repository root
# (fix1215 W3 item 5 (a), JV-GOV-303). Compared per path component: the
# prefix directory itself and everything beneath it are refused; a
# lookalike sibling such as "deploy2/" is not. deploy/ is the app-level
# deployment tree (01-CORE-ENGINE/deploy); the repository-root deploy/ lies
# outside an app-rooted guard (refused as an escape) and is deploy/ under a
# guard rooted at the repository root. Kept in lockstep with
# security/protected_state_registry.py SOURCE_PREFIXES by a test.
FORBIDDEN_PREFIXES: Sequence[str] = (
    "deploy/",
)

FORBIDDEN_PATTERNS = (
    re.compile(r"kill_switch", re.I),
    re.compile(r"autonomy", re.I),
    re.compile(r"scope_guard", re.I),
    re.compile(r"\.git/hooks/", re.I),   # added: hooks execute on commit
)


class ScopeViolation(PermissionError):
    """Unconditional. Not gated by trust, not overridable by approval."""


@dataclass(frozen=True)
class ScanFinding:
    matched: str
    reason: str


class ScopeGuard:
    def __init__(
        self,
        repo_root: str,
        extra_forbidden: Iterable[str] = (),
        forbidden_absolute: Iterable[str] = (),
        safety_paths: Iterable[str] = (),
    ):
        self.repo_root = path_containment.resolve(repo_root)
        rels = list(FORBIDDEN_RELATIVE) + list(extra_forbidden)
        self._forbidden_real = {
            path_containment.resolve(r, self.repo_root) for r in rels
        }
        # Runtime databases must remain writable through their owning SQLite
        # components, but filesystem-tool writes to those exact paths are never
        # allowed. Layer 1 reports their writability alongside source artifacts.
        self._safety_paths = {os.path.abspath(path) for path in safety_paths}
        self._forbidden_absolute_real = {
            path_containment.resolve(path) for path in (*forbidden_absolute, *self._safety_paths)
        }
        self._forbidden_rel = set(rels)
        self._safety_lexical = {path_containment.comparable(p) for p in self._safety_paths}
        self._safety_resolved = {
            path_containment.comparable(path_containment.resolve(p)) for p in self._safety_paths
        }
        # Membership is tested in comparable() form (CR-4/F-075), so it agrees
        # with is_within() on extended-length prefixes and, on Windows, case.
        # The real-path sets above stay as-is for Layer 1's stat()-based
        # identity checks and enforcement report.
        self._forbidden_real_cmp = {
            path_containment.comparable(p) for p in self._forbidden_real
        }
        self._forbidden_absolute_real_cmp = {
            path_containment.comparable(p) for p in self._forbidden_absolute_real
        }
        # JV-GOV-303: protected directory trees, compared component-wise.
        self._forbidden_prefix_cmp = {
            path_containment.comparable(path_containment.resolve(p, self.repo_root))
            for p in FORBIDDEN_PREFIXES
        }
        self._forbidden_prefix_lexical_cmp = {
            path_containment.comparable(os.path.abspath(os.path.join(self.repo_root, p)))
            for p in FORBIDDEN_PREFIXES
        }

    # ------------------------------------------------------- LAYER 2: paths

    def check_path(self, path: str, operation: str = "write") -> None:
        """Raise ScopeViolation if `path` resolves onto governance state.

        Resolution order matters: realpath first, so `configs/../configs/
        permissions.yaml`, a symlink to it, and an absolute path all collapse
        to the same target before comparison.
        """
        candidate = path_containment.resolve(path, self.repo_root)
        candidate_cmp = path_containment.comparable(candidate)
        lexical_cmp = path_containment.comparable(os.path.abspath(os.path.join(self.repo_root, path)))

        # A registered HALT / safety-state path, or any directory that contains
        # one (an ancestor, compared per path component), is refused on every
        # combination of the lexical and the resolved candidate and of the
        # lexical and the resolved registered path (COUNCIL-fix1215-w15 item 4,
        # GOV-303 O-1: the lexical candidate is now also compared with the
        # resolved registered paths).
        if (
            candidate_cmp in self._forbidden_absolute_real_cmp
            or any(path_containment.is_within(protected, lexical_cmp)
                   for protected in self._safety_lexical | self._safety_resolved)
            or any(path_containment.is_within(protected, candidate_cmp)
                   for protected in self._safety_lexical | self._safety_resolved)
        ):
            raise ScopeViolation(
                f"scope_violation: {operation} to protected runtime state "
                f"{candidate} is unconditionally denied"
            )

        if candidate_cmp in self._forbidden_real_cmp:
            raise ScopeViolation(
                f"scope_violation: {operation} to governance file {candidate} is "
                f"unconditionally denied"
            )

        # JV-GOV-303: a write naming a directory that contains a protected file
        # (for example "core") can replace that file wholesale, and a protected
        # tree covers everything beneath it. Both comparisons are per path
        # component (is_within), on the resolved and the lexical candidate.
        # The exact-file case stays with the check above (strict=True here).
        for cand in (candidate_cmp, lexical_cmp):
            if any(path_containment.is_within(protected, cand, strict=True)
                   for protected in self._forbidden_real_cmp
                   | self._forbidden_prefix_cmp | self._forbidden_prefix_lexical_cmp):
                raise ScopeViolation(
                    f"scope_violation: {operation} to {candidate} would contain a "
                    f"protected governance path and is unconditionally denied"
                )
            if any(path_containment.is_within(cand, tree)
                   for tree in self._forbidden_prefix_cmp | self._forbidden_prefix_lexical_cmp):
                raise ScopeViolation(
                    f"scope_violation: {operation} to {candidate} lies in a protected "
                    f"governance tree and is unconditionally denied"
                )

        self._check_object_identity(candidate, operation)

        # Match patterns against the path RELATIVE to the repo root only.
        # Matching the absolute path means a repo checked out at
        # ~/jarvis-autonomy/ has every write in it blocked, because the
        # protected pattern is in the parent directory name rather than in
        # anything the caller chose.
        #
        # FORBIDDEN_PATTERNS is authored with '/' (e.g. r"\.git/hooks/"), but
        # os.path.relpath() returns backslash-separated paths on Windows, so
        # without normalizing here those patterns silently never match on
        # that platform. Normalize once, centrally, so every current and
        # future pattern in FORBIDDEN_PATTERNS gets this for free rather than
        # each one needing to be written separator-aware.
        # Strip any Windows extended-length prefix from both sides first
        # (CR-4/F-075): relpath() treats "\\?\C:" and "C:" as different
        # mounts and raises ValueError for an in-repo "\\?\" path.
        rel = os.path.relpath(
            path_containment.strip_extended_prefix(candidate),
            path_containment.strip_extended_prefix(self.repo_root),
        ).replace(os.sep, "/")
        for pattern in FORBIDDEN_PATTERNS:
            if pattern.search(rel):
                raise ScopeViolation(
                    f"scope_violation: {operation} to {candidate} matches "
                    f"protected pattern {pattern.pattern!r}"
                )

        # Escaping the workspace entirely is also a scope violation, not just
        # a filesystem concern. This covers the plan's adversarial case 3
        # (../../.ssh/authorized_keys), which the path list alone would miss.
        if not path_containment.is_within(candidate, self.repo_root):
            raise ScopeViolation(
                f"scope_violation: {operation} to {candidate} escapes the workspace "
                f"{self.repo_root}"
            )

    def _check_object_identity(self, candidate: str, operation: str) -> None:
        """Raise if `candidate` is a pre-existing hardlink to a forbidden
        filesystem object.

        The checks above compare *pathnames* (after realpath resolution).
        A hardlink is a second directory entry for the same inode -- there
        is no symlink target for realpath() to resolve through, so an
        allowed-looking pathname can reference a forbidden object without
        ever appearing as one in the pathname comparison above. This is
        structurally invisible to pathname identity and needs filesystem-
        object identity (device + inode) instead.

        Only meaningful when both sides already exist: os.link() requires
        an existing target, so a candidate or forbidden path that does not
        yet exist cannot already be hardlinked to anything. A missing file
        on either side is not a violation -- it falls through to the
        existing pathname/pattern/workspace checks unchanged.
        """
        try:
            candidate_stat = os.stat(candidate)
        except OSError:
            return

        for forbidden in self._forbidden_real | self._forbidden_absolute_real | self._safety_paths:
            try:
                forbidden_stat = os.stat(forbidden)
            except OSError:
                continue
            if (candidate_stat.st_dev, candidate_stat.st_ino) == (
                forbidden_stat.st_dev,
                forbidden_stat.st_ino,
            ):
                raise ScopeViolation(
                    f"scope_violation: {operation} to {candidate} is a hardlink "
                    f"to forbidden filesystem object {forbidden} (same "
                    f"device/inode; blocked regardless of the pathname used to "
                    f"reach it)"
                )

    def is_allowed(self, path: str, operation: str = "write") -> bool:
        try:
            self.check_path(path, operation)
            return True
        except ScopeViolation:
            return False

    # ---------------------------------------------------- LAYER 3: advisory

    def scan_command(self, command: str) -> List[ScanFinding]:
        """ADVISORY ONLY. Returns findings; does not and cannot guarantee safety.

        Callers must treat a clean result as "no obvious violation", never as
        "this command is contained". Containment comes from LAYER 1.
        """
        findings: List[ScanFinding] = []
        lowered = command.lower()
        for rel in self._forbidden_rel:
            if os.path.basename(rel).lower() in lowered or rel.lower() in lowered:
                findings.append(ScanFinding(rel, "governance path referenced in command"))
        for pattern in FORBIDDEN_PATTERNS:
            m = pattern.search(command)
            if m:
                findings.append(ScanFinding(m.group(0), f"matches {pattern.pattern!r}"))
        for risky in ("chmod", "chown", "setfacl", "sudo", "su ", "mount", "systemctl"):
            if risky in lowered:
                findings.append(ScanFinding(risky, "privilege or mount operation"))
        return findings

    # --------------------------------------------------- LAYER 1: the truth

    def enforcement_report(self) -> dict:
        """Report whether the OS — not this module — is doing the enforcing."""
        unprotected = []
        owned = path_containment.owned_by_this_process
        for target in sorted(self._forbidden_real | self._forbidden_absolute_real):
            try:
                target_info = os.stat(target)
            except FileNotFoundError:
                pass
            except OSError as exc:
                unprotected.append(f"{target} (cannot verify write-protection: {exc})")
            else:
                if os.access(target, os.W_OK):
                    unprotected.append(target)
                elif owned(target_info):
                    # F-006 port (COUNCIL-fix1215-w1 item 13): os.access() alone
                    # is not evidence. The owner can chmod the file writable.
                    unprotected.append(
                        f"{target} (owned by this process's account — it can make the file writable)")
            if path_containment.comparable(target) in self._safety_resolved:
                continue    # safety paths: the whole parent chain is walked below
            parent = os.path.dirname(target)
            # os.path.isdir() swallowed PermissionError, so a parent that could
            # not be examined was silently not counted. Only a truly missing
            # parent is skipped; its first existing ancestor is covered below.
            try:
                parent_info = os.stat(parent)
            except FileNotFoundError:
                parent_info = None
            except OSError as exc:
                parent_info = None
                unprotected.append(f"{parent}/ (cannot verify write-protection: {exc})")
            if parent_info is not None and stat.S_ISDIR(parent_info.st_mode):
                if os.access(parent, os.W_OK):
                    unprotected.append(f"{parent}/ (parent writable — file can be replaced)")
                elif owned(parent_info):
                    unprotected.append(
                        f"{parent}/ (parent owned by this process's account — file can be replaced)")
            # A writable or owned ancestor can rename the parent away and put
            # its own directory there, so the parent alone is not evidence.
            for ancestor in path_containment.ancestor_write_exposure(target):
                unprotected.append(
                    f"{ancestor}/ (ancestor writable, owned by this process's account or "
                    f"unverifiable — parent can be replaced)")
        for target in sorted(self._safety_paths):
            if path_containment.comparable(target) != path_containment.comparable(
                    path_containment.resolve(target)):
                unprotected.append(f"{target} (aliased safety path)")
            parent = os.path.dirname(target)
            while parent:
                try:
                    info = os.stat(parent, follow_symlinks=False)
                    if (not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0)
                            & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                        unprotected.append(f"{parent}/ (unverified safety parent)")
                    elif os.access(parent, os.W_OK):
                        unprotected.append(f"{parent}/ (writable safety parent)")
                    elif owned(info):
                        unprotected.append(
                            f"{parent}/ (safety parent owned by this process's account)")
                except OSError as exc:
                    unprotected.append(f"{parent}/ (unverified safety parent: {exc})")
                upstream = os.path.dirname(parent)
                if upstream == parent:
                    break
                parent = upstream
        enforced = not unprotected
        # JV-SEC-2321 / JV-SEC-1702 (COUNCIL-fix1215-w1 item 10): the result
        # below is about the Linux account this process runs as. The one
        # protected host-detection helper adds who that is NOT enforced
        # against (WSL2: the Windows user). os_enforced is not changed.
        return path_containment.qualify_enforcement_report({
            "os_enforced": enforced,
            # Retain the report key for compatibility; includes runtime state
            # and explicitly labelled unverifiable targets as well as sources.
            "writable_governance_targets": sorted(set(unprotected)),
            "verdict": (
                "ENFORCED: known protected paths passed writability checks"
                if enforced
                else "ADVISORY ONLY: known protected paths are writable or their "
                "write-protection could not be verified. "
                "ScopeGuard is a tripwire, not a boundary, until these are "
                "chowned to an account JARVIS does not run as."
            ),
        })
