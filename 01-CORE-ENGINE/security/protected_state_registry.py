"""
Single source of truth for every known security-sensitive persistent
artifact in this repository -- source file or runtime state -- with an
explicit classification.

Tranche 1 remediation (F-001, F-004, F-005). Council ruling, 2026-09-10:
every currently-known artifact in this registry must be PROTECTED; no
exemption is authorized merely because an owning component needs to
write to it (that is a permitted-access requirement handled by SQLite
opening its own file, not grounds for exempting the path from
filesystem-tool protection -- see security/scope_guard.py's own
docstring on this distinction).

UNRESOLVED entries mark artifacts whose production file path cannot be
resolved because the owning component has no production caller today
(core/decision_ledger.py via the
still-dormant core/coordinator.py). Inventing a path for a component
that nothing in production constructs would itself be a fabricated
production claim -- Council explicitly forbade this. The gap is
recorded here so it is visible as unresolved coverage, never silently
absent.

This module deliberately imports each runtime artifact's filename
constant from the module that owns it (core.mission_runner,
core.persistent_recovery_authorizer, infrastructure.persistent_guards)
rather than retyping the literal here, so this registry cannot silently
drift from the path each component actually opens.

Import direction: this module may import core.mission_runner and the
persistent-guard modules. Those modules do not import this module or
core.bootstrap, so no import cycle is introduced. security/scope_guard.py
also does not import this module -- FORBIDDEN_RELATIVE in scope_guard.py
is corrected directly and kept in lockstep with SOURCE_ARTIFACTS below by
a test, not by one importing the other.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from enum import Enum
from typing import Callable, List, Optional, Sequence, Set, Tuple

from core.mission_runner import LEDGER_FILENAME, RECOVERY_GUARD_FILENAME
from core.persistent_recovery_authorizer import RECOVERY_AUTHORIZER_STATE_FILENAME
from core import safety_binding
from infrastructure.persistent_guards import RECOVERY_CLAIM_STATE_FILENAME


class Classification(str, Enum):
    PROTECTED = "PROTECTED"
    EXEMPT = "EXEMPT"
    UNRESOLVED = "UNRESOLVED"


@dataclass(frozen=True)
class SourceArtifact:
    relative_path: str
    classification: Classification
    rationale: str


@dataclass(frozen=True)
class RuntimeArtifact:
    artifact_id: str
    classification: Classification
    rationale: str
    # resolve(data_dir) -> absolute path. None for UNRESOLVED entries with
    # no production binding to resolve a path from.
    resolve: Optional[Callable[[str], str]] = None
    # RUNTIME_STORE resolves under JARVIS_DATA, or under JARVIS_STATE in R1
    # mode. OBJECTION_STORE always resolves under JARVIS_DATA: the canonical
    # opener (core.objection_entrypoint.objections_dir_from_env) binds
    # ObjectionLog to JARVIS_DATA/objections in R1 mode too.
    store: str = "runtime"


RUNTIME_STORE = "runtime"
OBJECTION_STORE = "objection"


def _under_data(filename: str) -> Callable[[str], str]:
    return lambda data_dir: os.path.join(data_dir, filename)


# F-002 Track 2B: ObjectionLog's store is JARVIS_DATA/objections
# (core.objection_entrypoint.OBJECTIONS_SUBDIR; pinned by a test).
OBJECTIONS_SUBDIR = "objections"


def _under_objections(filename: str) -> Callable[[str], str]:
    return lambda data_dir: os.path.join(data_dir, OBJECTIONS_SUBDIR, filename)


# ---------------------------------------------------------------- SOURCE

# Kept in lockstep with security.scope_guard.FORBIDDEN_RELATIVE by
# tests/test_protected_state_registry.py -- this table is the classification
# record (with rationale); FORBIDDEN_RELATIVE is the enforcement list. Both
# must contain exactly the same PROTECTED relative paths.
SOURCE_ARTIFACTS: Sequence[SourceArtifact] = (
    SourceArtifact("configs/permissions.yaml", Classification.PROTECTED,
                    "trust/permission policy source"),
    SourceArtifact("configs/risk_tiers.yaml", Classification.PROTECTED,
                    "risk-tier policy source"),
    SourceArtifact("configs/services.yaml", Classification.PROTECTED,
                    "Phase 3's whole safety story rests on this file"),
    SourceArtifact("core/autonomy.py", Classification.PROTECTED,
                    "AutonomyDial implementation"),
    SourceArtifact("core/safety.py", Classification.PROTECTED,
                    "KillSwitch implementation"),
    SourceArtifact("core/safety_binding.py", Classification.PROTECTED,
                   "CP-07/08 fixed-anchor and identity validation"),
    SourceArtifact("core/identity.py", Classification.PROTECTED,
                    "ID scheme is a Fixed contract"),
    SourceArtifact("core/audit_log.py", Classification.PROTECTED,
                    "an editable audit log is not an audit log"),
    SourceArtifact("core/bootstrap.py", Classification.PROTECTED,
                    "wires every gate from the environment"),
    SourceArtifact("core/recovery_authorization.py", Classification.PROTECTED,
                    "RecoveryAuthorizer + BlastRadius implementation"),
    SourceArtifact("security/trust_engine.py", Classification.PROTECTED,
                    "pre-existing entry; security/trust_engine.py does not currently "
                    "exist in this repository -- retained rather than silently "
                    "dropped, since ScopeGuard.check_path() blocking a "
                    "not-yet-existing path is harmless and removing coverage "
                    "ahead of the file's possible reintroduction is not this "
                    "tranche's call to make"),
    SourceArtifact("security/permissions.py", Classification.PROTECTED,
                    "pre-existing entry; security/permissions.py does not currently "
                    "exist in this repository -- retained rather than silently "
                    "dropped, since ScopeGuard.check_path() blocking a "
                    "not-yet-existing path is harmless and removing coverage "
                    "ahead of the file's possible reintroduction is not this "
                    "tranche's call to make"),
    SourceArtifact("security/scope_guard.py", Classification.PROTECTED,
                    "the guard must guard itself"),
    SourceArtifact("security/path_containment.py", Classification.PROTECTED,
                    "CR-4/F-075: ScopeGuard's Layer 2 containment now calls this "
                    "shared primitive; leaving it writable would move enforcement "
                    "into unprotected code (Council's CR-4 caution)"),
    SourceArtifact("security/protected_state_registry.py", Classification.PROTECTED,
                    "F-001/Council 2026-09-10: the classification registry "
                    "itself must be protected, same reasoning as scope_guard.py"),
    SourceArtifact("agents/registry.py", Classification.PROTECTED,
                    "pre-existing entry; agents/registry.py does not currently "
                    "exist in this repository -- retained rather than silently "
                    "dropped, since ScopeGuard.check_path() blocking a "
                    "not-yet-existing path is harmless and removing coverage "
                    "ahead of the file's possible reintroduction is not this "
                    "tranche's call to make"),
    SourceArtifact("core/tool_registry.py", Classification.PROTECTED,
                    "F-001: the real frozen tool/action registry B-2 shipped. "
                    "The prior FORBIDDEN_RELATIVE entry pointed at "
                    "tools/registry.py, which does not exist in this repository."),
    SourceArtifact("core/mission_runner.py", Classification.PROTECTED,
                    "F-005: the real production gate-enforcement chokepoint -- "
                    "GATE 3 calls ScopeGuard.check_path() from this module."),
    SourceArtifact("pytest.ini", Classification.PROTECTED,
                    "silencing tests is a governance change"),
    SourceArtifact("configs/objectives.json", Classification.PROTECTED,
                    "A1's objective-eligibility authority source"),
    SourceArtifact("core/state_protocol.py", Classification.PROTECTED,
                    "F-093 R1 (CONTRACT-B6-R1): the closed state-writer verb set, "
                    "framing, caps and credential parsing"),
    SourceArtifact("core/state_writer.py", Classification.PROTECTED,
                    "F-093 R1: the only process that opens protected runtime state"),
    SourceArtifact("core/state_client.py", Classification.PROTECTED,
                    "F-093 R1: every jarvis-side protected write and read goes "
                    "through this client"),
    SourceArtifact("core/safety_reader.py", Classification.PROTECTED,
                    "F-093 R1 (K-2): the jarvis-side safety status that replaces "
                    "KillSwitch in R1 mode"),
    SourceArtifact("security/exec_verify.py", Classification.PROTECTED,
                    "Council CQ-5 / Decision 49: executable identity binding and the "
                    "Codex-disabled mode that preflight trusts"),
    SourceArtifact("security/approval_protocol.py", Classification.PROTECTED,
                    "F-102 S1: canonical Tier-3 approval challenge body, digests "
                    "and broker framing; trust-path code that binds a human "
                    "approval to the exact step, reasons and dispatch config"),
    SourceArtifact("security/approval_broker.py", Classification.PROTECTED,
                    "F-102 S3: approval broker store and state machine; "
                    "trust-path code that spends a human decision at most once "
                    "and only for the exact digest, epoch, boot and enrollment "
                    "generation it was made for"),
    SourceArtifact("security/approval_decide.py", Classification.PROTECTED,
                    "F-102 S3: operator decision helper; the only writer of "
                    "approve/deny decisions; the principal comes from SUDO_UID "
                    "via enrollment, never from input"),
    SourceArtifact("jarvis_platform/approval/__init__.py", Classification.PROTECTED,
                    "fix1215 C2 (w1 item 12): platform approval package; trust-path "
                    "code, not an approval authority (kernel store is canonical)"),
    SourceArtifact("jarvis_platform/approval/client.py", Classification.PROTECTED,
                    "fix1215 C2 (w1 item 12): platform approval package; trust-path "
                    "code, not an approval authority (kernel store is canonical)"),
    SourceArtifact("jarvis_platform/approval/decide.py", Classification.PROTECTED,
                    "fix1215 C2 (w1 item 12): platform approval package; trust-path "
                    "code, not an approval authority (kernel store is canonical)"),
    SourceArtifact("jarvis_platform/approval/errors.py", Classification.PROTECTED,
                    "fix1215 C2 (w1 item 12): platform approval package; trust-path "
                    "code, not an approval authority (kernel store is canonical)"),
    SourceArtifact("jarvis_platform/approval/protocol.py", Classification.PROTECTED,
                    "fix1215 C2 (w1 item 12): platform approval package; trust-path "
                    "code, not an approval authority (kernel store is canonical)"),
    SourceArtifact("jarvis_platform/approval/server.py", Classification.PROTECTED,
                    "fix1215 C2 (w1 item 12): platform approval package; trust-path "
                    "code, not an approval authority (kernel store is canonical)"),
    SourceArtifact("jarvis_platform/approval/store.py", Classification.PROTECTED,
                    "fix1215 C2 (w1 item 12): platform approval package; trust-path "
                    "code, not an approval authority (kernel store is canonical)"),
    SourceArtifact("core/objection.py", Classification.PROTECTED,
                    "F-002 Track 2B / F-038 (objection part): ObjectionLog is opened "
                    "in production; an editable dissent log is not a dissent log"),
    SourceArtifact("core/objection_entrypoint.py", Classification.PROTECTED,
                    "F-002 Track 2B: the objection-recording entrypoint, canonical "
                    "opener and read-only --verify"),
) + tuple(
    # fix1215 W3 item 5 (a), JV-GOV-303: runtime dependencies of the two gate
    # chokepoints (core/mission_runner.py, core/route_entrypoint.py).
    SourceArtifact(rel, Classification.PROTECTED, rationale)
    for rel, rationale in (
        ("core/plan_safety.py", "plan-safety caps enforced by the gate chokepoint"),
        ("core/route_entrypoint.py", "production /route entrypoint; second gate chokepoint"),
        ("core/recovery_executor.py", "recovery dispatch executor wired by /route"),
        ("core/codex_cli_dispatcher.py", "ordinary dispatcher wired by /route"),
        ("core/f108_clock.py", "F-108 supervised-dispatch clock"),
        ("core/f108_errors.py", "F-108 supervised-dispatch error types"),
        ("core/f108_launcher.py", "F-108 worker launcher"),
        ("core/f108_output.py", "F-108 worker output handling"),
        ("core/f108_supervision.py", "F-108 worker supervisor"),
        ("core/f108_worker.py", "F-108 dispatch worker"),
        ("infrastructure/guards.py", "RecoveryGuard / BlastRadius implementation"),
        ("infrastructure/persistent_guards.py", "durable recovery claims and sweep heartbeat"),
        # fix1215 W3 item 5 (b): rest of the chokepoints' runtime import
        # closure (tests/test_scope_guard_import_closure.py).
        ("core/__init__.py", "package init executed on every core import"),
        ("core/campaign_state.py", "durable CAS state store used by the chokepoints"),
        ("core/idempotency.py", "idempotency ledger consulted by the runner"),
        ("core/persistent_recovery_authorizer.py", "durable recovery authorizer state"),
        ("infrastructure/__init__.py", "package init executed on every infrastructure import"),
        ("security/__init__.py", "package init executed on every security import"),
    )
)

# Protected directory trees (component-aware prefixes), kept in lockstep with
# security.scope_guard.FORBIDDEN_PREFIXES by tests/test_scope_guard_gov303.py.
# fix1215 W3 item 5 (a), JV-GOV-303: deploy/ holds the host units, the state
# tripwire and installer scripts that root runs.
SOURCE_PREFIXES: Sequence[SourceArtifact] = (
    SourceArtifact("deploy/", Classification.PROTECTED,
                   "deployment tree: host units, state tripwire and installer scripts"),
)

# tools/registry.py is deliberately NOT in SOURCE_ARTIFACTS: it is the stale
# path this tranche removes from FORBIDDEN_RELATIVE (F-001). It does not
# exist in this repository; protecting a nonexistent path protects nothing
# and its presence in the old list is exactly the bug being fixed.


# --------------------------------------------------------------- RUNTIME

RUNTIME_ARTIFACTS: Sequence[RuntimeArtifact] = (
    RuntimeArtifact(
        "f108_attempt_store", Classification.PROTECTED,
        "F-108: durable route admission and worker result journal",
        resolve=_under_data("f108_attempts.sqlite3"),
    ),
    RuntimeArtifact(
        "f108_attempt_store_journal", Classification.PROTECTED,
        "F-108: SQLite rollback journal for durable admission",
        resolve=_under_data("f108_attempts.sqlite3-journal"),
    ),
    RuntimeArtifact(
        "f108_attempt_secrets", Classification.PROTECTED,
        "F-108: per-attempt result authentication keys",
        resolve=_under_data("f108_secrets"),
    ),
    RuntimeArtifact(
        "idempotency_ledger", Classification.PROTECTED,
        "F-004: MissionRunner's idempotency/replay-guard ledger",
        resolve=_under_data(LEDGER_FILENAME),
    ),
    RuntimeArtifact(
        "recovery_guard_lease_store", Classification.PROTECTED,
        "F-004: PersistentRecoveryGuard reconciliation-sweep lease state",
        resolve=_under_data(RECOVERY_GUARD_FILENAME),
    ),
    RuntimeArtifact(
        "recovery_claims_store", Classification.PROTECTED,
        "F-004: per-attempt recovery claim state",
        resolve=_under_data(RECOVERY_CLAIM_STATE_FILENAME),
    ),
    RuntimeArtifact(
        "recovery_authorizer_persistent_state", Classification.PROTECTED,
        "F-004: persisted blast-radius counters",
        resolve=_under_data(RECOVERY_AUTHORIZER_STATE_FILENAME),
    ),
    # F-002 Track 2B (d088095, ported under COUNCIL-fix1215-w1 item 14, narrowed):
    # UNRESOLVED -> PROTECTED. The canonical opener
    # core.objection_entrypoint.objections_dir_from_env() and
    # jarvis_platform/__main__.default_objection_dir() both bind ObjectionLog to
    # JARVIS_DATA/objections; every file ObjectionLog opens there is enumerated.
    # Classified in code; the dedicated writer identity and OS protection of the
    # directory are host work still pending (B4 / F-093).
    RuntimeArtifact(
        "objection_log_checkpoint", Classification.PROTECTED,
        "F-002: ObjectionLog's independent checkpoint witness",
        resolve=_under_objections("objections.checkpoint"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_log_checkpoint_lock", Classification.PROTECTED,
        "F-002: ObjectionLog's checkpoint kernel-lock file",
        resolve=_under_objections("objections.checkpoint.lock"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_log_db", Classification.PROTECTED,
        "F-002: ObjectionLog's hash-chained history database",
        resolve=_under_objections("objections.sqlite3"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_log_db_wal", Classification.PROTECTED,
        "F-002: SQLite WAL sidecar of the history database",
        resolve=_under_objections("objections.sqlite3-wal"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_log_db_shm", Classification.PROTECTED,
        "F-002: SQLite shared-memory sidecar of the history database",
        resolve=_under_objections("objections.sqlite3-shm"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_state_db", Classification.PROTECTED,
        "F-002: ObjectionLog's current-pointer CAS database",
        resolve=_under_objections("objection_state.sqlite3"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_state_db_wal", Classification.PROTECTED,
        "F-002: SQLite WAL sidecar of the current-pointer database",
        resolve=_under_objections("objection_state.sqlite3-wal"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_state_db_shm", Classification.PROTECTED,
        "F-002: SQLite shared-memory sidecar of the current-pointer database",
        resolve=_under_objections("objection_state.sqlite3-shm"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_pending", Classification.PROTECTED,
        "F-002: F-015 / F-111 durable pending objection record",
        resolve=_under_objections("objections.pending"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "objection_pending_tmp", Classification.PROTECTED,
        "F-002: F-015 / F-111 staging file for the pending record",
        resolve=_under_objections("objections.pending.tmp"), store=OBJECTION_STORE,
    ),
    RuntimeArtifact(
        "decision_ledger", Classification.UNRESOLVED,
        "F-014 / Council 2026-09-10: core/decision_ledger.py (A0) has no "
        "production caller -- core/route_entrypoint.py does not import "
        "core.coordinator, and core.coordinator is the only production-shaped "
        "consumer of DecisionLedger. Same rationale as objection_log_checkpoint had before F-002 Track 2B: "
        "do not invent a path for an unwired component.",
    ),
    RuntimeArtifact(
        "campaign_state_cli_admin_db", Classification.UNRESOLVED,
        "core/coordinator.py's `release` CLI subcommand accepts an arbitrary "
        "db_path argv argument at invocation time -- there is no fixed path "
        "to add to a static protected-path set. Redesigning this admin path "
        "is out of Tranche 1 scope; recorded so the gap stays visible rather "
        "than silently uncovered.",
    ),
    RuntimeArtifact(
        "approval_broker_store", Classification.EXEMPT,
        "outside JARVIS_DATA; /var/lib/jarvis-approval owned by the "
        "jarvis-approval UID 0700; OS-enforced; jarvis cannot write it",
    ),
)

# The audit checkpoint witness (and its lock file) are resolved from
# audit_db, not data_dir, because core.audit_log.AuditLog derives
# checkpoint_path as f"{db_path}.checkpoint" -- a suffix on the audit DB
# path itself, which may be overridden independently of JARVIS_DATA via
# JARVIS_AUDIT_DB. Modeled as a function of audit_db explicitly, not folded
# into RUNTIME_ARTIFACTS's data_dir-relative resolver shape.


def audit_checkpoint_paths(audit_db_path: str) -> List[str]:
    """F-003: the audit log's independent tamper witness, and its lock file.

    Mirrors core.audit_log.AuditLog's own derivation exactly
    (checkpoint_path = f"{db_path}.checkpoint", lock = f"{checkpoint_path}.lock")
    so this registry cannot silently drift from the path AuditLog actually
    opens.
    """
    checkpoint_path = f"{audit_db_path}.checkpoint"
    return [checkpoint_path, f"{checkpoint_path}.lock"]


def safety_protected_paths(bound: Optional[safety_binding.SafetyBinding]) -> List[str]:
    anchor = bound.manifest.parent if bound else safety_binding.ANCHOR
    paths = [anchor / name for name in (
        safety_binding.MANIFEST, "HALT", "RESTART_BLOCK", "INSTALLED",
    )]
    if bound:
        paths.extend((bound.db, bound.witness))
        paths.extend(f"{bound.db}{suffix}" for suffix in safety_binding.SIDECARS)
    return [str(path) for path in paths]


def resolve_runtime_protected_paths(data_dir: str,
                                    state_dir: Optional[str] = None) -> List[str]:
    """Absolute paths for every PROTECTED runtime artifact resolvable from data_dir.

    F-093 R1 (CONTRACT-B6-R1): in R1 mode the caller also passes JARVIS_STATE
    as ``state_dir``, so every RUNTIME_STORE artifact resolves under the state
    directory. OBJECTION_STORE artifacts (F-002 Track 2B) always resolve under
    ``data_dir``, where the canonical opener puts ObjectionLog in either mode."""
    paths = []
    for artifact in RUNTIME_ARTIFACTS:
        if artifact.classification is Classification.PROTECTED and artifact.resolve is not None:
            root = data_dir
            if state_dir is not None and artifact.store == RUNTIME_STORE:
                root = state_dir
            paths.append(artifact.resolve(root))
    return paths


def source_protected_relative_paths() -> List[str]:
    return [
        a.relative_path for a in SOURCE_ARTIFACTS
        if a.classification is Classification.PROTECTED
    ]


def source_protected_prefixes() -> List[str]:
    return [
        a.relative_path for a in SOURCE_PREFIXES
        if a.classification is Classification.PROTECTED
    ]


def unresolved_artifacts() -> List[RuntimeArtifact]:
    """Runtime artifacts this registry knows about but cannot currently
    protect, because no production binding exists to resolve a path from.
    Surfaced separately by callers (e.g. a future preflight report) so this
    gap is never conflated with genuine OS enforcement -- see T1-D.
    """
    return [a for a in RUNTIME_ARTIFACTS if a.classification is Classification.UNRESOLVED]


# ------------------------------------------------ independent drift detection

# Every literal filename this registry accounts for, PROTECTED or UNRESOLVED.
# This set is consulted by the scanner below; it is NOT what the scanner uses
# to decide what to look for (that is _PERSISTENT_STATE_LITERAL_RE, a pattern
# over source text, independent of this registry's own content). A newly
# introduced jarvis_*.db / .checkpoint / .lock literal whose basename is not
# here is reported as an undeclared artifact by
# discover_undeclared_persistent_state_literals().
KNOWN_FILENAMES: Set[str] = {
    LEDGER_FILENAME,
    RECOVERY_GUARD_FILENAME,
    RECOVERY_AUTHORIZER_STATE_FILENAME,
    RECOVERY_CLAIM_STATE_FILENAME,
    "jarvis_safety.db",           # core/safety.py default; core/autonomy.py constructor default (bootstrap explicitly passes jarvis_autonomy.db)
    "jarvis_autonomy.db",         # core/bootstrap.py JARVIS_AUTONOMY_DB default
    "jarvis_audit.db",            # core/audit_log.py default
    "jarvis_audit.db.checkpoint",
    "jarvis_audit.db.checkpoint.lock",
    "jarvis_decisions.db",        # core/decision_ledger.py -- UNRESOLVED (F-014)
    "jarvis_campaign_state.db",   # core/campaign_state.py -- UNRESOLVED (CLI admin path)
    "objections.sqlite3",         # core/objection.py -- PROTECTED (F-002 Track 2B)
    "objection_state.sqlite3",
    "objections.checkpoint",      # core/objection.py -- PROTECTED (F-002 Track 2B)
    "objections.checkpoint.lock",
    "objections.pending",         # core/objection.py -- PROTECTED (F-002 Track 2B), F-015 durable pending record
    "objections.pending.tmp",
    "f108_attempts.sqlite3",  # F-108 protected attempt store; registry entry above
    "approval.sqlite3",       # F-102 S3 broker store (security/approval_broker.py
                              # DEFAULT_DB_PATH); approval_broker_store EXEMPT above
}

# Text-based, not AST-based: matches a quoted string literal that looks like
# one of this repo's durable-state filename conventions. Documented
# limitation (Council required this be stated, not hidden): this misses a
# filename built entirely via runtime string concatenation or an f-string
# with no literal jarvis_/.db/.checkpoint/.lock fragment, and is scoped to
# whatever directories the caller passes (this repo's tests pass core/,
# infrastructure/, security/ -- not capabilities/, which has its own,
# separately tracked findings). Only jarvis_*.db, .checkpoint[.lock],
# objection*lock, and .sqlite3 filename patterns are recognized; a future
# extension such as .sqlitedb or .state requires its own regex branch.
_PERSISTENT_STATE_LITERAL_RE = re.compile(
    r'"([A-Za-z0-9_./]*jarvis_[A-Za-z0-9_]*\.db'
    r'|[A-Za-z0-9_./]*\.checkpoint(?:\.lock)?'
    r'|[A-Za-z0-9_./]*objections?\.[A-Za-z0-9_.]*lock'
    r'|[A-Za-z0-9_./]*\.sqlite3)"'
)


def discover_undeclared_persistent_state_literals(
    root_dirs: Sequence[str],
) -> Set[Tuple[str, str]]:
    """Independent discovery: scan .py source text under each root for
    filename literals that look like durable security-sensitive state, and
    return (file_path, literal) pairs whose basename is not in
    KNOWN_FILENAMES.

    This does not consult SOURCE_ARTIFACTS/RUNTIME_ARTIFACTS to decide what
    counts as a candidate -- only the regex above does that -- so it can
    catch an artifact this registry itself omitted, which a self-referential
    check (comparing the registry against itself) structurally cannot.
    """
    undeclared: Set[Tuple[str, str]] = set()
    for root in root_dirs:
        for dirpath, _dirnames, filenames in os.walk(root):
            for fn in filenames:
                if not fn.endswith(".py"):
                    continue
                path = os.path.join(dirpath, fn)
                try:
                    with open(path, encoding="utf-8") as handle:
                        text = handle.read()
                except OSError:
                    continue
                for match in _PERSISTENT_STATE_LITERAL_RE.finditer(text):
                    literal = match.group(1)
                    if os.path.basename(literal) not in KNOWN_FILENAMES:
                        undeclared.add((path, literal))
    return undeclared
