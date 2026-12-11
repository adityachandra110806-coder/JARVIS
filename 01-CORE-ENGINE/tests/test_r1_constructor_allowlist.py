"""WP-C C-T24 (CONTRACT-B6-R1 r2.3, section 2 "Grep gate") and Council
COUNCIL-b6r1-trip-sweeprole-r1 Q2 (contract 6 WP-C, reconciliation_sweep
paragraph).

C-T24: in non-test code under core/ security/ infrastructure/ jarvis_platform/
capabilities/, every construction of a protected-store object
(``AuditLog(``, ``AutonomyDial(``, ``IdempotencyLedger(``, ``KillSwitch(``,
``RecoveryReservationStore(``, ``_open_campaign_state_with_retry(``,
``PersistentRecoveryGuard(``, ``ReadOnlyAuditLog(``) and every ``.conn`` on an
audit object must be in the explicit allowlist below (file, enclosing
function, reason, whether R1 reaches it). New hits fail. The R1 remote objects
(``StateClient``, ``SafetyReader``, ``RemoteAuditLog``, ``RemoteAutonomyDial``,
``RemoteIdempotencyLedger``, ``SocketTransport``, ``StateClient.from_*``) may
be constructed only in core/state_client.py, core/safety_reader.py and
core/bootstrap.py.

The check is an AST scan (calls by bare name or by attribute, e.g.
``safety.KillSwitch(``); comments and docstrings never match. Import aliases
of a watched name are refused so a renamed constructor cannot escape the scan.

Q2 (exact ruling text in the contract): ``StateClient.sweep_pass`` supplies
the fixed wire role and exposes no role parameter; its sole production caller
is ``core/reconciliation_sweep.py::run_one_sweep``, after its literal-role
preflight returns GO; no environment, CLI, payload or retained runtime setting
may select the preflight role. ``SWEEP_ROLE`` may appear in production only
in its core/state_protocol.py declaration, the SWEEP_PASS schema validator
(``_role``) and as the fixed wire value in ``StateClient.sweep_pass``.

Cases marked ``xfail(strict=True, reason="pending WP-C core wiring")`` fail
at the WP-C client tip 0986fd1 only because the R1 wiring (intake/computer
``switch_for_environment``, ``__main__`` ``rt.ledger_factory()``, the
``run_one_sweep`` R1 branch) is not built yet; strict means they turn into
failures (XPASS) the moment the wiring lands, so the marker must then be
removed.
"""

import ast
import inspect
from pathlib import Path

import pytest

from core import state_client as sc
from core import state_protocol as sp
from tests._r1_support import DAEMON_UID, STORE_GID, ScriptedTransport

ROOT = Path(__file__).resolve().parents[1]
SCAN_ROOTS = ("core", "security", "infrastructure", "jarvis_platform", "capabilities")
PENDING = "pending WP-C core wiring"

# --------------------------------------------------------------- watched names
STORE_CONSTRUCTORS = frozenset({
    "AuditLog", "AutonomyDial", "IdempotencyLedger", "KillSwitch", "RecoveryReservationStore",
    "_open_campaign_state_with_retry", "PersistentRecoveryGuard", "ReadOnlyAuditLog",
})
AUDIT_CONN = ".conn"
REMOTE_CONSTRUCTORS = frozenset({
    "StateClient", "SafetyReader", "RemoteAuditLog", "RemoteAutonomyDial",
    "RemoteIdempotencyLedger", "SocketTransport",
})
STATE_CLIENT_FACTORIES = frozenset({"from_environment", "from_binding"})
REMOTE_ALLOWED_MODULES = frozenset({"core/state_client.py", "core/safety_reader.py",
                                    "core/bootstrap.py"})

# R1 reach values: "no" (never reached in R1 mode: legacy branch, refused
# before the call, dev/sim only), "writer" (runs inside the jarvis-state
# writer process, which owns the stores), "definition" (the store class's own
# internals, reached only through an allowlisted constructor).
R1_VALUES = frozenset({"no", "writer", "definition"})


class Entry:
    """One allowlisted (file, function, name). ``prefix``: the function field
    names a class whose every method is covered. ``stable``: the call is
    expected to stay after WP-C wiring (a stale stable entry fails)."""

    def __init__(self, path, function, name, reason, r1, *, prefix=False, stable=True):
        self.path, self.function, self.name = path, function, name
        self.reason, self.r1, self.prefix, self.stable = reason, r1, prefix, stable

    def covers(self, hit):
        path, function, name, _ = hit
        if path != self.path or name != self.name:
            return False
        if self.prefix:
            return function == self.function or function.startswith(self.function + ".")
        return function == self.function

    def __repr__(self):
        return f"{self.path}::{self.function} {self.name}"


ALLOWLIST = (
    # core/bootstrap.py: Runtime builds the local gates in legacy mode only; in
    # R1 it builds SafetyReader/Remote* instead (contract 6 WP-C bootstrap).
    # Exact methods (REVIEW-C2 L-1): a local store added to Runtime._init_r1 (or
    # any other Runtime method) is a new hit and fails.
    Entry("core/bootstrap.py", "Runtime.__init__", "KillSwitch",
          "legacy-mode KillSwitch; R1 builds SafetyReader", "no"),
    Entry("core/bootstrap.py", "Runtime.__init__", "AutonomyDial",
          "legacy-mode dial; R1 builds RemoteAutonomyDial", "no"),
    Entry("core/bootstrap.py", "Runtime.__init__", "AuditLog",
          "legacy-mode audit; R1 builds RemoteAuditLog", "no"),
    Entry("core/bootstrap.py", "Runtime._legacy_ledger", "IdempotencyLedger",
          "legacy ledger_factory; R1 ledger_factory returns RemoteIdempotencyLedger", "no"),
    # core/mission_runner.py:698 default ledger when no ledger and no factory.
    Entry("core/mission_runner.py", "MissionRunner.__init__", "IdempotencyLedger",
          "legacy default ledger (W10); R1 uses rt.ledger_factory()", "no"),
    # core/route_entrypoint.py
    Entry("core/route_entrypoint.py", "run_one_step", "IdempotencyLedger",
          "legacy ledger (W10); R1 uses rt.ledger_factory()", "no"),
    Entry("core/route_entrypoint.py", "build_guard_provider._provider", "PersistentRecoveryGuard",
          "recovery guard (W11); R1 refuses recovery steps first (RECOVERY_NOT_AVAILABLE_IN_R1)",
          "no"),
    Entry("core/route_entrypoint.py", "build_recovery_authorizer",
          "_open_campaign_state_with_retry",
          "recovery authorizer store (W13); R1 refuses recovery steps first", "no"),
    # core/reconciliation_sweep.py legacy pass (W14), factored out of run_one_sweep with no
    # preflight call (REVIEW-P1 finding 3); R1 sends SWEEP_PASS and never reaches it.
    Entry("core/reconciliation_sweep.py", "_sweep_pass_body", "_open_campaign_state_with_retry",
          "legacy sweep pass (W14); R1 branch sends SWEEP_PASS instead", "no"),
    Entry("core/reconciliation_sweep.py", "_sweep_pass_body", "RecoveryReservationStore",
          "legacy sweep pass (W14); R1 branch sends SWEEP_PASS instead", "no"),
    # core/f108_launcher.py (W17): R1 refuses F108 before any open.
    Entry("core/f108_launcher.py", "reconcile_terminal", "IdempotencyLedger",
          "F-108 (W17); R1 -> F108_NOT_AVAILABLE_IN_R1 before any open", "no"),
    Entry("core/f108_launcher.py", "reconcile_terminal", "AuditLog",
          "F-108 (W17); R1 -> F108_NOT_AVAILABLE_IN_R1 before any open", "no"),
    # core/safety_reader.py: switch_for_environment legacy branch (W16).
    Entry("core/safety_reader.py", "switch_for_environment", "KillSwitch",
          "legacy-mode switch; R1 returns SafetyReader", "no"),
    # core/state_writer.py: the writer process itself (jarvis-state) owns the stores.
    Entry("core/state_writer.py", "_status_child_verdict", "KillSwitch",
          "writer status supervisor child reads the safety store", "writer"),
    Entry("core/state_writer.py", "StateWriter._v_trip", "KillSwitch",
          "writer TRIP (3.7)", "writer"),
    Entry("core/state_writer.py", "StateWriter._v_audit_read_recent", AUDIT_CONN,
          "writer AUDIT_READ_RECENT", "writer"),
    Entry("core/state_writer.py", "StateWriter._v_audit_read_by_correlation", AUDIT_CONN,
          "writer AUDIT_READ_BY_CORRELATION", "writer"),
    Entry("core/state_writer.py", "StateWriter._sweep_pass_admitted", "_open_campaign_state_with_retry",
          "writer SWEEP_PASS (3.8, R-5)", "writer"),
    Entry("core/state_writer.py", "StateWriter._sweep_pass_admitted", "RecoveryReservationStore",
          "writer SWEEP_PASS (3.8, R-5)", "writer"),
    Entry("core/state_writer.py", "bound_store_timeouts", AUDIT_CONN,
          "writer sets SQLite busy timeouts on its own connections", "writer"),
    Entry("core/state_writer.py", "main", "AuditLog", "writer startup (3.10)", "writer"),
    Entry("core/state_writer.py", "main", "AutonomyDial", "writer startup (3.10)", "writer"),
    Entry("core/state_writer.py", "main", "IdempotencyLedger", "writer startup (3.10)", "writer"),
    # infrastructure: store classes' own internals.
    Entry("infrastructure/guards.py", "RecoveryGuard.__post_init__", "RecoveryReservationStore",
          "RecoveryGuard internals (W11)", "definition"),
    Entry("infrastructure/guards.py", "RecoveryGuard.use_reservation_store",
          "RecoveryReservationStore", "RecoveryGuard internals (W11)", "definition"),
    Entry("infrastructure/persistent_guards.py", "PersistentRecoveryGuard.__post_init__",
          "_open_campaign_state_with_retry", "PersistentRecoveryGuard internals (W12)",
          "definition"),
    Entry("infrastructure/persistent_guards.py", "PersistentRecoveryGuard.use_campaign_state",
          "_open_campaign_state_with_retry", "PersistentRecoveryGuard internals (W12)",
          "definition"),
    # jarvis_platform
    Entry("jarvis_platform/daemon/intake.py", "_open_audit", "AuditLog",
          "legacy intake audit (W3); R1 returns core.state_client.open_audit()", "no"),
    Entry("jarvis_platform/api/server.py", "_Handler._audit", AUDIT_CONN,
          "legacy audit view (W6); R1 uses read_recent, never .conn", "no"),
    Entry("jarvis_platform/report/morning.py", "_audit_rows", AUDIT_CONN,
          "legacy morning rows (W6); R1 uses read_by_correlation", "no"),
    Entry("jarvis_platform/report/morning.py", "_readonly_audit", "ReadOnlyAuditLog",
          "legacy morning report; R1 uses open_audit(), no ReadOnlyAuditLog by path", "no"),
    Entry("jarvis_platform/sim/harness.py", "Sim._boot", "IdempotencyLedger",
          "simulation harness, legacy mode only (refuses in R1)", "no"),
    Entry("jarvis_platform/sim/scenarios.py", "s13", AUDIT_CONN,
          "simulation tamper scenario, legacy mode only (W5)", "no"),
    # capabilities harnesses (W9/W10): refuse in R1.
    Entry("capabilities/demo_harness.py", "run_project", "IdempotencyLedger",
          "capability demo harness; refuses in R1", "no"),
    Entry("capabilities/memory_documents_integration_harness.py",
          "run_development_integration_harness", "IdempotencyLedger",
          "capability integration harness; refuses in R1", "no"),
    Entry("capabilities/memory_documents_integration_harness.py",
          "run_development_integration_harness", AUDIT_CONN,
          "capability integration harness; refuses in R1", "no"),
    # W10 after the WP-C platform wiring: build_daemon uses runner_ledger(rt), which returns
    # rt.ledger_factory() and opens a local ledger only for a runtime without one and without
    # any R1 marker (it refuses an R1 runtime).
    Entry("jarvis_platform/__main__.py", "runner_ledger", "IdempotencyLedger",
          "W10: legacy-only fallback when the Runtime has no ledger_factory; refuses R1", "no"),
)

# Empty since the WP-C core + platform wiring were stacked on b6r1/c-client:
# intake.halt_state and computer._kill_switch use switch_for_environment()
# (W16) and build_daemon uses runner_ledger() -> rt.ledger_factory() (W10).
PENDING_WIRING_REMOVALS = ()


# --------------------------------------------------------------------- scanner
def _audit_receiver(node):
    value = node.value
    if isinstance(value, ast.Name):
        ident = value.id
    elif isinstance(value, ast.Attribute):
        ident = value.attr
    else:
        return False
    return "audit" in ident.lower()


def _call_name(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def scan_source(text, relpath):
    """Return (store_hits, remote_hits, alias_hits); each hit is
    (relpath, enclosing qualname or "<module>", name, lineno)."""
    tree = ast.parse(text)
    store, remote, aliases = [], [], []
    watched = STORE_CONSTRUCTORS | REMOTE_CONSTRUCTORS

    def visit(node, stack):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, stack + [child.name])
                continue
            where = ".".join(stack) or "<module>"
            if isinstance(child, ast.Call):
                name = _call_name(child)
                if name in STORE_CONSTRUCTORS:
                    store.append((relpath, where, name, child.lineno))
                elif name in REMOTE_CONSTRUCTORS or name in STATE_CLIENT_FACTORIES:
                    remote.append((relpath, where, name, child.lineno))
            elif isinstance(child, ast.Attribute) and child.attr == "conn" and _audit_receiver(child):
                store.append((relpath, where, AUDIT_CONN, child.lineno))
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                for alias in child.names:
                    base = alias.name.rsplit(".", 1)[-1]
                    if base in watched and alias.asname not in (None, base):
                        aliases.append((relpath, where, f"{alias.name} as {alias.asname}",
                                        child.lineno))
            visit(child, stack)

    visit(tree, [])
    return store, remote, aliases


def production_files():
    for top in SCAN_ROOTS:
        for path in sorted((ROOT / top).rglob("*.py")):
            rel = path.relative_to(ROOT)
            if "tests" in rel.parts or rel.name.startswith("test_"):
                continue
            yield path, rel.as_posix()


_CACHE = {}


def census():
    if not _CACHE:
        store, remote, aliases = [], [], []
        for path, rel in production_files():
            s, r, a = scan_source(path.read_text(encoding="utf-8"), rel)
            store += s
            remote += r
            aliases += a
        _CACHE.update(store=store, remote=remote, aliases=aliases)
    return _CACHE


def _fmt(hits):
    return "\n".join(f"  {p}:{line} in {fn}: {name}" for p, fn, name, line in hits)


# ------------------------------------------------------------------- C-T24
def test_c_t24_scanner_detects_every_pattern():
    """The gate is not vacuous: every watched form is found, comments and
    docstrings are not."""
    src = '''
"""AuditLog(x) in a docstring is not a call."""
# KillSwitch( in a comment is not a call
from core import safety
def f(rt, audit):
    AuditLog(1); AutonomyDial(2); IdempotencyLedger(3); safety.KillSwitch()
    RecoveryReservationStore(4); _open_campaign_state_with_retry(5)
    PersistentRecoveryGuard(6); ReadOnlyAuditLog(7)
    audit.conn; rt.audit.conn; self_conn = rt.other.conn
class C:
    def m(self):
        StateClient(); SafetyReader(None); StateClient.from_environment()
        RemoteAuditLog(c); RemoteAutonomyDial(c); RemoteIdempotencyLedger(c); SocketTransport(1, 2)
from core.audit_log import AuditLog as Plain
import core.safety_reader.SafetyReader as SR
'''
    store, remote, aliases = scan_source(src, "x.py")
    assert sorted(h[2] for h in store) == sorted(
        list(STORE_CONSTRUCTORS) + [AUDIT_CONN, AUDIT_CONN])
    assert {h[1] for h in store} == {"f"}
    assert sorted(h[2] for h in remote) == sorted(list(REMOTE_CONSTRUCTORS) + ["from_environment"])
    assert {h[1] for h in remote} == {"C.m"}
    assert len(aliases) == 2


def test_c_t24_allowlist_entries_are_documented():
    for entry in ALLOWLIST + PENDING_WIRING_REMOVALS:
        assert entry.name in STORE_CONSTRUCTORS | {AUDIT_CONN}, entry
        assert entry.reason.strip(), entry
        assert entry.r1 in R1_VALUES, entry
        assert (ROOT / entry.path).is_file(), entry
    # REVIEW-C2 L-1: the wiring is final, so every entry is exact and stable
    # (a stale entry fails test_c_t24_stable_allowlist_entries_still_match).
    for entry in ALLOWLIST:
        assert entry.stable and not entry.prefix, entry


def test_c_t24_every_store_constructor_hit_is_allowlisted():
    tolerated = ALLOWLIST + PENDING_WIRING_REMOVALS
    unknown = [h for h in census()["store"] if not any(e.covers(h) for e in tolerated)]
    assert not unknown, ("new protected-store constructor or audit .conn outside the C-T24 "
                         "allowlist (add an entry with file, function, reason and R1 reach "
                         "only under review):\n" + _fmt(unknown))


def test_c_t24_stable_allowlist_entries_still_match():
    hits = census()["store"]
    stale = [e for e in ALLOWLIST if e.stable and not any(e.covers(h) for h in hits)]
    assert not stale, f"stale C-T24 allowlist entries (remove them): {stale}"


FORMER_PENDING_WIRING = (
    Entry("jarvis_platform/daemon/intake.py", "halt_state", "KillSwitch",
          "W16: replaced by core.safety_reader.switch_for_environment()", "no"),
    Entry("jarvis_platform/tools/computer.py", "_kill_switch", "KillSwitch",
          "W16: replaced by switch_for_environment() with only explicit env overrides", "no"),
    Entry("jarvis_platform/__main__.py", "build_daemon", "IdempotencyLedger",
          "W10: replaced by runner_ledger() -> rt.ledger_factory()", "no"),
)


def test_c_t24_pending_wiring_constructors_are_gone():
    hits = census()["store"]
    assert PENDING_WIRING_REMOVALS == ()
    remaining = [h for h in hits if any(e.covers(h) for e in FORMER_PENDING_WIRING)]
    assert not remaining, "WP-C wiring regressed:\n" + _fmt(remaining)


def test_c_t24_remote_objects_constructed_only_in_allowed_modules():
    outside = [h for h in census()["remote"] if h[0] not in REMOTE_ALLOWED_MODULES]
    assert not outside, ("StateClient/SafetyReader/remote objects constructed outside "
                         f"{sorted(REMOTE_ALLOWED_MODULES)}:\n" + _fmt(outside))


def test_c_t24_no_aliased_import_of_a_watched_constructor():
    aliases = census()["aliases"]
    assert not aliases, "a watched constructor is imported under another name:\n" + _fmt(aliases)


# ------------------------------------------------------------------ Q2 rules
def _tree(rel):
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"))


def _qualified_nodes(tree):
    """Yield (qualname, node) for every node, qualname of its enclosing def."""
    def visit(node, stack):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                yield ".".join(stack + [child.name]), child
                yield from visit(child, stack + [child.name])
                continue
            yield ".".join(stack) or "<module>", child
            yield from visit(child, stack)
    yield from visit(tree, [])


def _function(tree, qualname):
    for where, node in _qualified_nodes(tree):
        if where == qualname and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return node
    raise AssertionError(f"{qualname} not found")


SWEEP_ROLE_ALLOWED = frozenset({
    ("core/state_protocol.py", "<module>"),          # the declaration
    ("core/state_protocol.py", "_role"),             # SWEEP_PASS schema validator
    ("core/state_client.py", "StateClient.sweep_pass"),  # the fixed wire value
})


def _sweep_role_sites():
    sites = []
    for path, rel in production_files():
        for where, node in _qualified_nodes(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Name) and node.id == "SWEEP_ROLE":
                sites.append((rel, where, node.lineno))
            elif isinstance(node, ast.Attribute) and node.attr == "SWEEP_ROLE":
                sites.append((rel, where, node.lineno))
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name.rsplit(".", 1)[-1] == "SWEEP_ROLE" or alias.asname == "SWEEP_ROLE":
                        sites.append((rel, where, node.lineno))
    return sites


def test_q2_sweep_role_appears_only_in_the_three_allowed_places():
    sites = _sweep_role_sites()
    outside = [s for s in sites if (s[0], s[1]) not in SWEEP_ROLE_ALLOWED]
    assert not outside, f"SWEEP_ROLE used outside the Council Q2 places: {outside}"
    assert {(s[0], s[1]) for s in sites} == SWEEP_ROLE_ALLOWED
    # the declaration is the one literal
    decl = [n for where, n in _qualified_nodes(_tree("core/state_protocol.py"))
            if where == "<module>" and isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "SWEEP_ROLE" for t in n.targets)]
    assert len(decl) == 1
    assert isinstance(decl[0].value, ast.Constant) and decl[0].value.value == "reconciliation_sweep"
    assert sp.SWEEP_ROLE == "reconciliation_sweep"


def test_q2_sweep_pass_exposes_no_role_parameter():
    params = list(inspect.signature(sc.StateClient.sweep_pass).parameters.values())
    assert [p.name for p in params] == ["self", "report_sha256"]
    assert params[1].kind is inspect.Parameter.KEYWORD_ONLY
    assert not any(p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
                   for p in params)


def test_q2_sweep_pass_sends_the_fixed_wire_role():
    def handler(verb, args):
        assert verb == "SWEEP_PASS"
        return {"swept": True, "results": {}, "persistent_failures": [], "heartbeat_at": 1.0,
                "refused": None}

    transport = ScriptedTransport(handler)
    client = sc.StateClient(DAEMON_UID, STORE_GID, transport=transport)
    digest = "a" * 64
    client.sweep_pass(report_sha256=digest)
    assert transport.sent == [(sp.STATE, "SWEEP_PASS", {
        "role": "reconciliation_sweep", "preflight_go": True, "report_sha256": digest})]
    with pytest.raises(TypeError):
        client.sweep_pass(report_sha256=digest, role="anything")  # noqa
    with pytest.raises(TypeError):
        client.sweep_pass(digest)  # noqa


def _sweep_pass_calls():
    calls = []
    for path, rel in production_files():
        for where, node in _qualified_nodes(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and _call_name(node) == "sweep_pass":
                calls.append((rel, where, node))
    return calls


def test_q2_no_production_sweep_pass_caller_outside_run_one_sweep():
    outside = [(rel, where, n.lineno) for rel, where, n in _sweep_pass_calls()
               if (rel, where) != ("core/reconciliation_sweep.py", "run_one_sweep")]
    assert not outside, f"sweep_pass called outside run_one_sweep: {outside}"


def _preflight_calls(fn):
    return [n for n in ast.walk(fn) if isinstance(n, ast.Call) and _call_name(n) == "preflight"]


def test_q2_preflight_role_is_a_fixed_literal_everywhere():
    """No production caller passes a computed role; only run_one_sweep passes
    one, as the literal; run_one_sweep takes only rt and reads no env/argv."""
    for path, rel in production_files():
        for where, node in _qualified_nodes(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and _call_name(node) == "preflight"):
                continue
            if rel == "core/bootstrap.py" and where.startswith("Runtime"):
                continue  # Runtime's own internal delegation, if any
            roles = [k for k in node.keywords if k.arg == "role" or k.arg is None]
            assert not node.args, f"{rel}:{node.lineno} positional preflight argument"
            if roles:
                assert (rel, where) == ("core/reconciliation_sweep.py", "run_one_sweep"), \
                    f"{rel}:{node.lineno} selects a preflight role"
                assert len(roles) == 1 and isinstance(roles[0].value, ast.Constant) \
                    and roles[0].value.value == "reconciliation_sweep", f"{rel}:{node.lineno}"
    fn = _function(_tree("core/reconciliation_sweep.py"), "run_one_sweep")
    assert [a.arg for a in fn.args.args] == ["rt"]
    assert not fn.args.kwonlyargs and fn.args.vararg is None and fn.args.kwarg is None
    names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)} | \
        {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
    assert not names & {"environ", "getenv", "argv", "environb"}
    assert len(_preflight_calls(fn)) == 1


def test_q2_run_one_sweep_is_the_sole_sweep_pass_caller_after_go():
    calls = _sweep_pass_calls()
    assert [(rel, where) for rel, where, _ in calls] == [
        ("core/reconciliation_sweep.py", "run_one_sweep")]
    call = calls[0][2]
    # receiver: the Runtime's state client
    assert isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Attribute)
    assert call.func.value.attr == "state_client"
    # only the report digest, by keyword; no role, no payload
    assert not call.args and [k.arg for k in call.keywords] == ["report_sha256"]
    # after the literal-role preflight and its GO check
    fn = _function(_tree("core/reconciliation_sweep.py"), "run_one_sweep")
    preflight_line = _preflight_calls(fn)[0].lineno
    go_checks = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.If)
                 and isinstance(n.test, ast.UnaryOp) and isinstance(n.test.op, ast.Not)
                 and "go" in ast.unparse(n.test)]
    assert go_checks and preflight_line < min(go_checks) < call.lineno
