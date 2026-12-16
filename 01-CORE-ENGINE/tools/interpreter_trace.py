"""
Interpreter passthrough tracer.  Sequence step 3 (E-2), executable form.

The ordering document is right that grep is not enough:

    "But don't stop at grep. You need to trace:
     LLM output -> plan -> tool registry -> tool arguments -> executor -> interpreter"

A name-based grep answers "does the word `command` appear". The question that
matters is "can a value the model chose reach an interpreter". Those differ in
both directions: a parameter called `payload` can reach `subprocess`, and a
parameter called `command` can be a harmless enum.

This module does an AST taint trace instead. It is deliberately noisy in the
safe direction — it reports candidates for human confirmation. A clean run is
evidence, not proof, and `main()` says so in its output.

    python -m tools.interpreter_trace /path/to/jarvis-repo
    python -m tools.interpreter_trace /path/to/repo --json > trace.json

Exit codes (for files selected by the repository walk):
  0 = complete scan with no CRITICAL findings, or --help
  1 = at least one CRITICAL finding, even if the scan is incomplete
  2 = usage error (including an invalid root)
  3 = incomplete scan with no CRITICAL findings
A scan is incomplete if a selected file could not be read, decoded, or parsed.
The report includes all findings and an INCOMPLETE SCAN summary for any
incomplete scan. With --json, the summary goes to stderr and the findings
array stays on stdout. Text mode prints both to stdout.

WHAT IT MISSES (stated so a clean report is not over-read):
  * dynamic dispatch: getattr(mod, name)(...) where name is computed
  * taint through instance attributes across methods (self.cmd = payload["x"])
  * taint through module-level globals into functions (module and class bodies
    are traced as scopes of their own, JV-SEC-1001, but their taint is not
    carried into the functions that read those names)
  * anything resolved at runtime from config or the database
  * indirect linkage is same-file and name-dependent: the callee's OWN parameter
    must already be taint-classified. There is no interprocedural summarization
    or cross-file propagation (deferred).
  * return values are syntactically over-approximated: anything touching taint
    in a call expression taints its result, even an unused argument. This can
    misattribute safe returns, while module-global sources can be missed (deferred).
  * file-content tracking is bounded to direct builtin open(...) bindings via
    `with ... as f`, `f = open(...)`, or annotated assignment, then `f.write(...)`.
    Literal modes w/a/x, optionally b/t and/or +, and r+ variants are supported
    (positional or mode=). Paths are string/bytes literals or local names with
    statement-ordered bindings; no filesystem normalization is performed.
    Further handle aliases, containers, passed handles, other write APIs,
    dynamic modes/paths, branch/loop precision, and cross-function file content
    are unsupported. Only plain/annotated assignments and with bindings update
    path/handle facts; other rebinding forms are not modeled. Visible shadowing
    of open disables recognition. Facts conservatively persist after safe overwrites.
  * import aliases (`import subprocess as sp`, `from os import system`) are
    resolved from absolute imports anywhere in the file, without scope or
    rebinding analysis (over-reports a shadowed alias; relative imports and
    re-exports through other modules are not resolved).
  * taint propagates through assignment, augmented assignment, for/async-for
    targets, comprehension targets (scoped) and walrus; loop-carried taint is
    not iterated to a fixpoint, and taint is never removed by reassignment.
    Attribute/subscript targets (`for self.x in ...`, `d[k] += ...`) taint every
    name in the target, including the base object (over-reports, never under).
  * shell= is CRITICAL only for a truthy CONSTANT; shell=<variable> is not
    resolved. Receiver taint counts only for path methods (open, unlink,
    write_text, write_bytes). Written content does not taint a pure delete
    sink (os.remove, unlink, shutil.rmtree) whose argument IS the written path
    (bare name or literal): deletion depends on the path only, and path taint
    is still checked. Compound arguments (e.g. os.remove(open(f).read())) keep
    the content check.
  * A value read back from a file whose written content is tainted is itself
    tainted (<handle>.read/readline/readlines on a builtin-open handle,
    open(p).read...(), Path(p).read_text/read_bytes) and propagates like any
    other taint. Only same-scope files with recorded tainted content count;
    iteration over a handle, aliases such as q = Path(p), handles bound through a
    tuple target (a, b = open(f), 1) or stored in a container, and nested
    functions reading a file written in the enclosing function are not resolved.
  * A process launch (subprocess.*, run_cmd, containment/procs wrappers, ...) is
    CRITICAL only when its command/argv VALUES carry data from a recognized model
    or plan payload source (MODEL_PAYLOAD_SOURCES: payload["cmd"], step.get(...),
    a parameter named payload/plan/step/...). A wrapper's own parameter name
    (argv, cmd, command, args) alone stays HIGH, as does a constant argv that runs
    a file with tainted written content. The source list is name-based: model data
    under another name is reported HIGH, never dropped (JV-MNT-1002).
  * YAML exemptions require unambiguous module-scope PyYAML imports; visible
    rebinding anywhere in the file fails closed, even in unrelated scopes.
    Custom safe subclasses, factories, and runtime mutations are not resolved.
Those need a human read of the executor. This tool narrows where to look.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from dataclasses import dataclass, asdict
from enum import Enum
from typing import Dict, List, Optional, Sequence, Set, Tuple


class Severity(str, Enum):
    CRITICAL = "CRITICAL"   # arbitrary code/command execution
    HIGH = "HIGH"           # arbitrary filesystem, SQL, or deserialization
    MEDIUM = "MEDIUM"       # arbitrary network target (SSRF), arbitrary import
    INFO = "INFO"


# Parameter / key names that plausibly carry model- or user-chosen values.
# From the ordering document's list, plus the ones its list omits.
TAINT_NAMES: Set[str] = {
    "command", "cmd", "script", "shell", "exec", "eval", "code", "args",
    "url", "path", "filename", "query", "body", "sql", "statement",
    "payload", "input_payload", "effective_input_payload", "arguments",
    "params", "expression", "template", "target", "destination", "src",
    "objective", "prompt", "plan", "step", "action_input", "tool_input",
    "argv",   # JV-SEC-1000: the platform's tools take the model's command as `argv`
}

# Containers whose subscripts are model-controlled.
TAINT_CONTAINERS: Set[str] = {
    "payload", "input_payload", "effective_input_payload", "arguments",
    "args", "params", "plan", "step", "action", "tool_input", "kwargs",
}

# Receivers that make a bare .execute() call an actual SQL sink. Without this
# constraint every method named execute() is reported HIGH, which is the fastest
# way to teach someone to ignore the tool's output.
DB_RECEIVERS: Set[str] = {
    "conn", "connection", "cursor", "cur", "db", "database", "session",
    "engine", "tx", "txn", "sqlite", "sqlite3", "c", "handle",
}
# A receiver name only has to CONTAIN one of these to plausibly denote a DB
# object -- DB_RECEIVERS' own exact-match set missed real, already-in-use
# naming variants (e.g. this repo's own `self._conn()` in core/audit_log.py)
# entirely. Deliberately excludes short/generic fragments ("c", "db" alone)
# that would defeat RECEIVER_CONSTRAINED's whole purpose if used as a
# substring instead of an exact name; those stay exact-match-only, via
# DB_RECEIVERS itself.
_DB_RECEIVER_KEYWORDS: Tuple[str, ...] = (
    "conn", "cursor", "database", "session", "engine", "sqlite", "handle",
)
RECEIVER_CONSTRAINED: Dict[str, Set[str]] = {
    "execute": DB_RECEIVERS,
    "executescript": DB_RECEIVERS,
    "executemany": DB_RECEIVERS,
}


def _looks_like_db_receiver(receiver: str, exact_names: Set[str]) -> bool:
    name = receiver.lower()
    if name in exact_names:
        return True
    return any(keyword in name for keyword in _DB_RECEIVER_KEYWORDS)

# (dotted callee, severity, note). Matched on the tail of the attribute chain.
SINKS: Sequence[Tuple[str, Severity, str]] = (
    ("os.system",              Severity.CRITICAL, "shell execution"),
    ("os.popen",               Severity.CRITICAL, "shell execution"),
    ("os.execv",               Severity.CRITICAL, "process replacement"),
    ("os.execve",              Severity.CRITICAL, "process replacement"),
    ("os.spawnv",              Severity.CRITICAL, "process spawn"),
    ("os.execl",               Severity.CRITICAL, "process replacement"),
    ("os.execle",              Severity.CRITICAL, "process replacement"),
    ("os.execlp",              Severity.CRITICAL, "process replacement (PATH lookup)"),
    ("os.execlpe",             Severity.CRITICAL, "process replacement (PATH lookup)"),
    ("os.execvp",              Severity.CRITICAL, "process replacement (PATH lookup)"),
    ("os.execvpe",             Severity.CRITICAL, "process replacement (PATH lookup)"),
    ("os.spawnl",              Severity.CRITICAL, "process spawn"),
    ("os.spawnle",             Severity.CRITICAL, "process spawn"),
    ("os.spawnlp",             Severity.CRITICAL, "process spawn (PATH lookup)"),
    ("os.spawnlpe",            Severity.CRITICAL, "process spawn (PATH lookup)"),
    ("os.spawnve",             Severity.CRITICAL, "process spawn"),
    ("os.spawnvp",             Severity.CRITICAL, "process spawn (PATH lookup)"),
    ("os.spawnvpe",            Severity.CRITICAL, "process spawn (PATH lookup)"),
    ("os.posix_spawn",         Severity.CRITICAL, "process spawn"),
    ("os.posix_spawnp",        Severity.CRITICAL, "process spawn (PATH lookup)"),
    ("os.startfile",           Severity.CRITICAL, "shell-associated launch (Windows)"),
    ("subprocess.getoutput",   Severity.CRITICAL, "shell execution (always shell=True)"),
    ("subprocess.getstatusoutput", Severity.CRITICAL, "shell execution (always shell=True)"),
    ("subprocess.run",         Severity.HIGH,     "subprocess (CRITICAL if shell=True)"),
    ("subprocess.Popen",       Severity.HIGH,     "subprocess (CRITICAL if shell=True)"),
    ("subprocess.call",        Severity.HIGH,     "subprocess (CRITICAL if shell=True)"),
    ("subprocess.check_call",  Severity.HIGH,     "subprocess (CRITICAL if shell=True)"),
    ("subprocess.check_output", Severity.HIGH,    "subprocess (CRITICAL if shell=True)"),
    ("asyncio.create_subprocess_shell", Severity.CRITICAL, "asyncio shell execution"),
    ("asyncio.create_subprocess_exec",  Severity.HIGH,     "asyncio subprocess"),
    ("subprocess_shell",       Severity.CRITICAL, "event-loop shell execution"),
    ("subprocess_exec",        Severity.HIGH,     "event-loop subprocess"),
    # JV-SEC-1000: the platform's named subprocess wrappers. The tracer follows one hop only,
    # so terminal.run -> run_cmd -> containment/procs -> Popen was never connected; treating
    # each wrapper as a sink closes that gap without a multi-hop call graph. Dotted names also
    # match through absolute import aliases (from ... import containment as box -> box.spawn).
    ("run_cmd",                Severity.HIGH,     "subprocess wrapper (CRITICAL if shell=True)"),
    ("contained_python",       Severity.HIGH,     "contained-python argv builder (then executed)"),
    ("containment.run",        Severity.HIGH,     "subprocess wrapper (CRITICAL if shell=True)"),
    ("containment.spawn",      Severity.HIGH,     "subprocess wrapper (CRITICAL if shell=True)"),
    ("cm.spawn",               Severity.HIGH,     "subprocess wrapper (containment imported as cm)"),
    ("procs.run",              Severity.HIGH,     "subprocess wrapper (CRITICAL if shell=True)"),
    ("eval",                   Severity.CRITICAL, "python evaluation"),
    ("exec",                   Severity.CRITICAL, "python execution"),
    ("compile",                Severity.CRITICAL, "python compilation"),
    ("__import__",             Severity.MEDIUM,   "dynamic import"),
    ("importlib.import_module", Severity.MEDIUM,  "dynamic import"),
    ("pickle.loads",           Severity.CRITICAL, "deserialization RCE"),
    ("pickle.load",            Severity.CRITICAL, "deserialization RCE"),
    ("yaml.load",              Severity.CRITICAL, "yaml.load without SafeLoader is RCE"),
    ("yaml.load_all",          Severity.CRITICAL, "yaml.load_all without SafeLoader is RCE"),
    ("yaml.unsafe_load",       Severity.CRITICAL, "yaml.unsafe_load is RCE"),
    ("yaml.unsafe_load_all",   Severity.CRITICAL, "yaml.unsafe_load_all is RCE"),
    ("marshal.loads",          Severity.CRITICAL, "deserialization"),
    ("open",                   Severity.HIGH,     "arbitrary file access"),
    ("shutil.rmtree",          Severity.HIGH,     "recursive delete"),
    ("shutil.move",            Severity.HIGH,     "arbitrary move"),
    ("os.remove",              Severity.HIGH,     "arbitrary delete"),
    ("unlink",                 Severity.HIGH,     "arbitrary delete"),
    ("os.rename",              Severity.HIGH,     "arbitrary rename"),
    ("os.chmod",               Severity.HIGH,     "permission change"),
    ("os.chown",               Severity.HIGH,     "ownership change"),
    ("write_text",             Severity.HIGH,     "arbitrary write"),
    ("write_bytes",            Severity.HIGH,     "arbitrary write"),
    ("execute",                Severity.HIGH,     "SQL execution (HIGH if not parameterized)"),
    ("executemany",            Severity.HIGH,     "batch SQL execution (HIGH if not parameterized)"),
    ("executescript",          Severity.CRITICAL, "multi-statement SQL"),
    ("requests.get",           Severity.MEDIUM,   "outbound request (SSRF)"),
    ("requests.post",          Severity.MEDIUM,   "outbound request (SSRF)"),
    ("urlopen",                Severity.MEDIUM,   "outbound request (SSRF)"),
    ("page.goto",              Severity.HIGH,     "browser navigation"),
    ("page.evaluate",          Severity.CRITICAL, "javascript execution in page"),
    ("adb",                    Severity.HIGH,     "android command"),
)

# JV-MNT-1002 (COUNCIL-fix1215-w6b item 45, option a; refined by COUNCIL-fix1215-w17 item 1):
# recognized process-launch sinks. A command/argv with data flow from a recognized model or plan
# payload source (MODEL_PAYLOAD_SOURCES) is CRITICAL, like os.execv. A wrapper's own parameter
# NAME alone (argv, cmd, command, args, ...) keeps the table severity (HIGH), as does taint only
# in another argument (cwd=, env=, input=, ...). Value: which positional arguments are the
# command/argv (index of the first one); keywords that name the command are below.
_LAUNCH_SINK_ARGV_START: Dict[str, int] = {
    "subprocess.run": 0, "subprocess.Popen": 0, "subprocess.call": 0,
    "subprocess.check_call": 0, "subprocess.check_output": 0,
    "asyncio.create_subprocess_exec": 0, "subprocess_exec": 1,
    "run_cmd": 0, "containment.run": 0, "containment.spawn": 0, "cm.spawn": 0, "procs.run": 0,
}
# Launch sinks that take the whole argv as *args rather than one sequence argument.
_LAUNCH_SINK_VARARGS: Set[str] = {"asyncio.create_subprocess_exec", "subprocess_exec"}
_LAUNCH_ARGV_KEYWORDS: Set[str] = {"args", "argv", "cmd", "command", "program"}

# JV-MNT-1002 (w17 item 1): recognized model or plan payload sources. A parameter with one of
# these names, or a subscript/accessor on one (payload["cmd"], plan.get("x")), is model data.
# Generic containers (args, params, kwargs) and wrapper parameter names are taint, not model data.
MODEL_PAYLOAD_SOURCES: Set[str] = {
    "payload", "input_payload", "effective_input_payload", "arguments", "plan", "step",
    "action", "tool_input", "action_input",
}


class _ModelTaint(str):
    """A taint reason whose data flow starts at a MODEL_PAYLOAD_SOURCES source (JV-MNT-1002).
    Propagation keeps the type, so a launch sink can tell model data from a wrapper parameter."""


def _carry(origin: Optional[str], text: str) -> str:
    """`text` as a model taint reason if `origin` is one, else as plain taint."""
    return _ModelTaint(text) if isinstance(origin, _ModelTaint) else text


@dataclass
class Finding:
    severity: str
    file: str
    line: int
    function: str
    sink: str
    note: str
    tainted_by: str
    snippet: str
    indirect: bool = False


def _dotted(node: ast.AST) -> str:
    """Render a call target as a dotted string, best effort."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Call):
        return _dotted(node.func)
    return ""


def _label(node: ast.AST, limit: int = 60) -> str:
    """Source text of an expression for a finding label (reporting only)."""
    text = ast.unparse(node)
    return text if len(text) <= limit else text[: limit - 3] + "..."


# Sinks whose effect depends only on WHICH path is acted on, never on the
# file's content, so written-content taint (F-011) is irrelevant to them.
_PATH_ONLY_DELETE_SINKS: Set[str] = {"os.remove", "unlink", "shutil.rmtree"}


def _match_sink(dotted: str) -> Optional[Tuple[str, Severity, str]]:
    """Match a call target against the sink table.

    Rewritten: the original mixed `or`/`and` without parentheses across three
    overlapping conditions, which made it both unreadable and wrong at the
    edges (`p.write_text(...)` was missed while any `.execute()` matched).
    Two explicit rules instead.

      dotted pattern ("os.system")  -> exact match, or a suffix on a "." boundary
      bare pattern   ("eval")       -> exact match, or the final attribute name

    Bare patterns listed in RECEIVER_CONSTRAINED additionally require a
    plausible receiver, so a template renderer's execute() is not reported as
    SQL execution.
    """
    if not dotted:
        return None
    parts = dotted.split(".")
    last = parts[-1]
    receiver = parts[-2] if len(parts) >= 2 else ""

    for pattern, sev, note in SINKS:
        if "." in pattern:
            matched = dotted == pattern or dotted.endswith("." + pattern)
        else:
            matched = dotted == pattern or last == pattern
            if matched and pattern in RECEIVER_CONSTRAINED:
                if receiver and not _looks_like_db_receiver(receiver, RECEIVER_CONSTRAINED[pattern]):
                    matched = False
        if matched:
            return (pattern, sev, note)
    return None


# Methods on a model-controlled container that hand back its contents. Same
# semantics as a subscript: what comes out was chosen by the model.
CONTAINER_ACCESSORS: Set[str] = {"get", "pop", "setdefault", "values", "items"}

# Path-object methods whose RECEIVER is the path being acted on, so taint in
# the receiver (Path(payload["p"]).open("w")) matters as much as an argument.
# Deliberately narrow: generic receiver taint on e.g. compile()/execute()
# would report every method call on a tainted object.
RECEIVER_TAINT_SINKS: Set[str] = {"open", "unlink", "write_text", "write_bytes"}


def _import_aliases(tree: ast.AST) -> Dict[str, Set[str]]:
    """Local name -> possible absolute dotted origins, from absolute imports.

    `import subprocess as sp` -> {"sp": {"subprocess"}};
    `from os import system`   -> {"system": {"os.system"}};
    `import os.path`          -> {"os": {"os"}} (identity; marks an imported name).
    Used only to ADD candidate spellings for sink matching (detection widens,
    never narrows): a name bound by several imports keeps every origin, and
    local rebinding is not modeled, so a shadowed alias can over-report.
    Relative imports (level > 0) are project modules and are not resolved.
    """
    aliases: Dict[str, Set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases.setdefault(alias.asname, set()).add(alias.name)
                else:
                    head = alias.name.split(".")[0]
                    aliases.setdefault(head, set()).add(head)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if alias.name != "*":
                    aliases.setdefault(alias.asname or alias.name, set()).add(
                        f"{node.module}.{alias.name}")
    return aliases


def _shell_truthy(node: ast.AST) -> bool:
    """shell=<constant> that subprocess would treat as true (True, 1, "x")."""
    return isinstance(node, ast.Constant) and bool(node.value)


def _write_capable_mode(mode: str) -> bool:
    return any(ch in mode for ch in "wax+")


def _verified_imports(tree: ast.AST) -> Dict[str, str]:
    """Only unique module-level imports with no visible conflicting binding."""
    candidates = {}
    imports = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                name = alias.asname or alias.name.split('.')[0]
                if alias.name == "yaml":
                    candidates[name] = "yaml"
                    imports[id(alias)] = name
        elif isinstance(stmt, ast.ImportFrom) and stmt.module == "yaml" and not stmt.level:
            for alias in stmt.names:
                if alias.name in {"SafeLoader", "CSafeLoader"}:
                    name = alias.asname or alias.name
                    candidates[name] = "yaml." + alias.name
                    imports[id(alias)] = name
    counts: Dict[str, int] = {}
    blocked = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.alias):
            name = node.asname or node.name.split('.')[0]
            if node.name == "*":
                blocked.update(candidates)
            if id(node) in imports:
                counts[name] = counts.get(name, 0) + 1
            else:
                blocked.add(name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            blocked.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            blocked.add(_dotted(node).split('.')[0])
            if node.attr in {"SafeLoader", "CSafeLoader"}:
                blocked.update(candidates)
        elif isinstance(node, ast.arg):
            blocked.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            blocked.add(node.name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            blocked.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            blocked.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            blocked.add(node.rest)
    return {name: identity for name, identity in candidates.items()
            if name not in blocked and counts.get(name) == 1}


class FunctionTracer(ast.NodeVisitor):
    """Intra-function taint propagation for one function body."""

    def __init__(self, path: str, func: ast.AST, source_lines: List[str], qualname: str,
                 verified_imports: Optional[Dict[str, str]] = None, builtin_open: bool = True,
                 import_aliases: Optional[Dict[str, Set[str]]] = None):
        self.path = path
        self.func = func
        self.lines = source_lines
        self.qualname = qualname
        self.tainted: Dict[str, str] = {}   # name -> why
        self.verified_imports = verified_imports or {}
        self.import_aliases = import_aliases or {}
        self.builtin_open = builtin_open
        self.file_handles: Dict[str, Tuple[object, str]] = {}
        self.path_values: Dict[str, object] = {}
        self.file_content: Dict[object, str] = {}
        self.read_handles: Dict[str, object] = {}   # handle name -> path key
        self.findings: List[Finding] = []
        self.calls_with_taint: List[Tuple[str, str, int]] = []  # (callee, why, line)

        for arg in self._all_args(func):
            if arg.arg.lower() in TAINT_NAMES:
                # Which parameters are taint is unchanged; model data is a subset (JV-MNT-1002).
                why = f"parameter {arg.arg!r}"
                self.tainted[arg.arg] = (_ModelTaint(why) if arg.arg.lower()
                                         in MODEL_PAYLOAD_SOURCES else why)

    @staticmethod
    def _all_args(func) -> List[ast.arg]:
        a = getattr(func, "args", None)
        if a is None:
            return []
        return list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs) + (
            [a.vararg] if a.vararg else []
        ) + ([a.kwarg] if a.kwarg else [])

    # ------------------------------------------------------------ taint check

    def _container_origin(self, base: str) -> Optional[str]:
        """Model-ness of a subscript/accessor on `base` (JV-MNT-1002): a recognized payload
        source, or a name bound from model data, is model data; other containers are not."""
        if base in MODEL_PAYLOAD_SOURCES:
            return _ModelTaint()
        return self.tainted.get(base)

    def _sub_reason(self, sub: ast.AST) -> Optional[str]:
        """Why this one AST node (not its children) is tainted, if it is."""
        if isinstance(sub, ast.Name) and sub.id in self.tainted:
            return self.tainted[sub.id]
        if isinstance(sub, ast.Subscript):
            base = _dotted(sub.value).split(".")[0]
            if base in TAINT_CONTAINERS or base in self.tainted:
                # Label only: render the real expression (plan.steps[0],
                # not plan['0']). Detection is decided above by `base`.
                key = (repr(sub.slice.value) if isinstance(sub.slice, ast.Constant)
                       else "...")
                return _carry(self._container_origin(base), f"{_label(sub.value)}[{key}]")
        if isinstance(sub, ast.Call):
            readback = self._readback_reason(sub)
            if readback:
                return readback
            callee = _dotted(sub.func)
            method = callee.rsplit(".", 1)[-1] if "." in callee else ""
            if method in CONTAINER_ACCESSORS:
                base = callee.rsplit(".", 1)[0].split(".")[0]
                if base in TAINT_CONTAINERS or base in self.tainted:
                    key = ""
                    if sub.args and isinstance(sub.args[0], ast.Constant):
                        key = str(sub.args[0].value)
                    receiver = callee.rsplit(".", 1)[0]
                    return _carry(self._container_origin(base), f"{receiver}.{method}({key!r})")
        if isinstance(sub, ast.Attribute):
            base = _dotted(sub).split(".")[0]
            if base in self.tainted:
                return self.tainted[base]
        return None

    def _taint_reason(self, node: ast.AST, model_only: bool = False) -> Optional[str]:
        """Why is this expression tainted, if it is? With model_only, only a reason whose data
        flow starts at a recognized model/plan payload source counts (JV-MNT-1002)."""
        for sub in ast.walk(node):
            why = self._sub_reason(sub)
            if why and (not model_only or isinstance(why, _ModelTaint)):
                return why
        return None

    def _flow_reason(self, node: ast.AST) -> Optional[str]:
        """The reason a value bound from `node` carries: model data first, so a mixed
        expression (argv + payload["x"]) keeps its model origin (JV-MNT-1002)."""
        return self._taint_reason(node, model_only=True) or self._taint_reason(node)

    def _open_path_arg(self, call: ast.Call) -> Optional[ast.AST]:
        """The path argument of a builtin open(...) call, else None."""
        if not (self.builtin_open and isinstance(call.func, ast.Name)
                and call.func.id == "open"):
            return None
        return call.args[0] if call.args else next(
            (kw.value for kw in call.keywords if kw.arg == "file"), None)

    def _readback_reason(self, call: ast.Call) -> Optional[str]:
        """Taint of a value read back from a file whose written content is tainted.

        Covers <handle>.read()/readline()/readlines() on a builtin-open handle,
        open(p).read...() and Path(p).read_text()/read_bytes(). Reads of files
        with no tainted content recorded in this scope stay untainted.
        """
        if not isinstance(call.func, ast.Attribute):
            return None
        method, receiver = call.func.attr, call.func.value
        path = None
        if method in ("read", "readline", "readlines"):
            if isinstance(receiver, ast.Name) and receiver.id in self.read_handles:
                key = self.read_handles[receiver.id]
                written = self.file_content.get(key)
                return _carry(written, f"read-back of {written} via {receiver.id}.{method}"
                              f" at line {call.lineno}") if written else None
            if isinstance(receiver, ast.Call):
                path = self._open_path_arg(receiver)
        elif method in ("read_text", "read_bytes"):
            if (isinstance(receiver, ast.Call) and receiver.args
                    and _dotted(receiver.func).rsplit(".", 1)[-1] in ("Path", "PurePath")):
                path = receiver.args[0]
        if path is None:
            return None
        written = self.file_content.get(self._path_key(path))
        return (_carry(written, f"read-back of {written} via {_label(call)} at line {call.lineno}")
                if written else None)

    def _snippet(self, lineno: int) -> str:
        idx = lineno - 1
        return self.lines[idx].strip() if 0 <= idx < len(self.lines) else ""

    # ---------------------------------------------------------------- visitors

    def _path_key(self, node: ast.AST):
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            return ("literal", node.value)
        if isinstance(node, ast.Name):
            return self.path_values.setdefault(node.id, ("name", node.id, object()))
        return None

    def _bind_file(self, target: ast.AST, value: Optional[ast.AST]) -> None:
        if not isinstance(target, ast.Name):
            for sub in ast.walk(target):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                    self.file_handles.pop(sub.id, None)
                    self.read_handles.pop(sub.id, None)
                    self.path_values[sub.id] = object()
            return
        key = self._path_key(value)
        self.file_handles.pop(target.id, None)
        self.read_handles.pop(target.id, None)
        self.path_values[target.id] = key if key is not None else object()
        if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id == "open"):
            return
        # Do not mistake a locally shadowed open for a builtin file handle.
        if not self.builtin_open:
            return
        path = value.args[0] if value.args else next(
            (kw.value for kw in value.keywords if kw.arg == "file"), None)
        # Any builtin-open handle can be read back from (read-back taint).
        read_key = self._path_key(path) if path is not None else None
        if read_key is not None:
            self.read_handles[target.id] = read_key
        mode = value.args[1] if len(value.args) > 1 else next(
            (kw.value for kw in value.keywords if kw.arg == "mode"), None)
        modes = {base + suffix for base in "wax" for suffix in
                 ("", "b", "t", "+", "b+", "+b", "t+", "+t")}
        modes.update({"r+", "rb+", "r+b", "rt+", "r+t"})
        if isinstance(mode, ast.Constant) and isinstance(mode.value, str) and mode.value in modes:
            key = self._path_key(path)
            if key is not None:
                self.file_handles[target.id] = (key, ast.unparse(path))

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars is not None:
                self._bind_file(item.optional_vars, item.context_expr)
        for stmt in node.body:
            self.visit(stmt)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        # Nested scopes inherit ordinary taint, but their new facts stay local.
        saved = (self.file_handles, self.path_values, self.file_content, self.tainted,
                 self.read_handles)
        self.file_handles, self.path_values, self.file_content = {}, {}, {}
        self.read_handles = {}
        self.tainted = self.tainted.copy()
        self.generic_visit(node)
        (self.file_handles, self.path_values, self.file_content, self.tainted,
         self.read_handles) = saved

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def _safe_yaml_loader(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return self.verified_imports.get(node.id) in {"yaml.SafeLoader", "yaml.CSafeLoader"}
        return (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and self.verified_imports.get(node.value.id) == "yaml"
                and node.attr in {"SafeLoader", "CSafeLoader"})

    def _file_reason(self, node: ast.AST) -> Optional[str]:
        for sub in ast.walk(node):
            key = self._path_key(sub)
            if key in self.file_content:
                written = self.file_content[key]
                used = f" -> path {ast.unparse(sub)}"
                # Label only: do not repeat the path when it is spelled the same.
                if written.endswith(used):
                    used = ""
                return f"{written}{used} -> this call"
        return None

    def visit_Assign(self, node: ast.Assign) -> None:
        why = self._flow_reason(node.value)
        if why:
            for tgt in node.targets:
                for sub in ast.walk(tgt):
                    if isinstance(sub, ast.Name):
                        self.tainted[sub.id] = why
        self.generic_visit(node)

        for tgt in node.targets:
            self._bind_file(tgt, node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value:
            why = self._flow_reason(node.value)
            if why and isinstance(node.target, ast.Name):
                self.tainted[node.target.id] = why
        self.generic_visit(node)
        self._bind_file(node.target, node.value)

    def _taint_targets(self, target: ast.AST, why: str) -> None:
        for sub in ast.walk(target):
            if isinstance(sub, ast.Name):
                self.tainted[sub.id] = why

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        # c += payload["x"]: the old value of c is kept, the new part is tainted.
        why = self._flow_reason(node.value)
        if why:
            self._taint_targets(node.target, why)
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        # Tainted before the body is visited; loop-carried taint created later
        # in the body is not fed back into earlier statements (no fixpoint).
        why = self._flow_reason(node.iter)
        if why:
            self._taint_targets(node.target, _carry(why, f"iteration over {why}"))
        self.generic_visit(node)

    visit_AsyncFor = visit_For

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        why = self._flow_reason(node.value)
        if why:
            self._taint_targets(node.target, why)
        self.generic_visit(node)

    def _visit_comprehension(self, node: ast.AST, results: List[ast.AST]) -> None:
        # Comprehension targets are scoped to the comprehension; only walrus
        # targets inside it bind in the enclosing scope (PEP 572).
        saved = self.tainted
        self.tainted = saved.copy()
        for gen in node.generators:
            self.visit(gen.iter)
            why = self._flow_reason(gen.iter)
            if why:
                self._taint_targets(gen.target, _carry(why, f"iteration over {why}"))
            for cond in gen.ifs:
                self.visit(cond)
        for expr in results:
            self.visit(expr)
        inner = self.tainted
        self.tainted = saved
        for sub in ast.walk(node):
            if isinstance(sub, ast.NamedExpr) and isinstance(sub.target, ast.Name):
                if sub.target.id in inner:
                    self.tainted[sub.target.id] = inner[sub.target.id]

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comprehension(node, [node.elt])

    visit_SetComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._visit_comprehension(node, [node.key, node.value])

    def _resolved_sink(self, dotted: str) -> Optional[Tuple[str, Severity, str]]:
        """Match the call target through import aliases first, then as written."""
        head, _, rest = dotted.partition(".")
        for origin in sorted(self.import_aliases.get(head, ())):
            sink = _match_sink(f"{origin}.{rest}" if rest else origin)
            if sink:
                return sink
        return _match_sink(dotted)

    def _launch_argv_taint(self, node: ast.Call, pattern: str) -> Optional[str]:
        """Why the command/argv of a recognized launch sink is tainted, else None (JV-MNT-1002)."""
        start = _LAUNCH_SINK_ARGV_START[pattern]
        positional = node.args[start:] if pattern in _LAUNCH_SINK_VARARGS else node.args[start:start + 1]
        # A *starred argument may supply the command wherever it appears.
        candidates = list(positional) + [a for a in node.args if isinstance(a, ast.Starred)]
        candidates += [kw.value for kw in node.keywords
                       if kw.arg is None or kw.arg in _LAUNCH_ARGV_KEYWORDS]
        for arg in candidates:
            # The VALUES in the argv must carry model data. A constant argv that runs a file
            # whose written content is tainted (python script.py) keeps the table severity:
            # that is the written-content rule, not the argv rule (w17 item 1).
            why = self._taint_reason(arg, model_only=True)
            if why:
                return why
        return None

    def visit_Call(self, node: ast.Call) -> None:
        if (isinstance(node.func, ast.Attribute) and node.func.attr == "write"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in self.file_handles and node.args):
            why = self._flow_reason(node.args[0])
            if why:
                key, path = self.file_handles[node.func.value.id]
                self.file_content[key] = _carry(why, (
                    f"written content from {why} via {node.func.value.id}.write"
                    f" at line {node.lineno} -> path {path}"))
        dotted = _dotted(node.func)
        sink = self._resolved_sink(dotted)

        # Any constant subprocess would treat as true (True, 1, "yes").
        shell_true = any(
            kw.arg == "shell" and _shell_truthy(kw.value) for kw in node.keywords
        )

        if sink:
            pattern, sev, note = sink
            why = None
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                # Skip written-content taint ONLY when a delete sink's argument
                # IS the written path itself (bare Name/Constant). A compound
                # argument (os.remove(open(f).read())) can derive the target
                # from the content, so it keeps the content check.
                bare_written_path = (
                    pattern in _PATH_ONLY_DELETE_SINKS
                    and isinstance(arg, (ast.Name, ast.Constant))
                    and self._path_key(arg) in self.file_content)
                why = self._taint_reason(arg) or (
                    None if bare_written_path else self._file_reason(arg))
                if why:
                    break
            # Path-object methods act on their receiver: Path(p).open("w").
            # Method form = an attribute call whose receiver is not an
            # imported name (io.open / os.open / gzip.open stay function form).
            receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
            method_form = receiver is not None and not (
                isinstance(receiver, (ast.Name, ast.Attribute))
                and _dotted(receiver).split(".")[0] in self.import_aliases
            )
            if not why and method_form and pattern in RECEIVER_TAINT_SINKS:
                why = self._taint_reason(receiver)
                if why:
                    why = f"{why} (call receiver)"

            # yaml.load / load_all with an explicit safe Loader is not a sink.
            if pattern in ("yaml.load", "yaml.load_all") and any(
                kw.arg == "Loader" and self._safe_yaml_loader(kw.value) for kw in node.keywords
            ):
                sink = None
            # open() in read mode is far less interesting than write mode.
            # Write-capable = any of w / a / x / + in the mode (r+ writes too).
            # Builtin open(file, mode); Path.open(mode) takes the mode first.
            elif pattern == "open":
                opaque = (any(isinstance(arg, ast.Starred) for arg in node.args)
                          or any(kw.arg in ("mode", None) for kw in node.keywords))
                if method_form:
                    # Method-form .open: Path.open(mode, ...) puts the mode first,
                    # while ZipFile/fsspec-style .open(name, mode) put it second.
                    # HIGH when either of the first two positional arguments is a
                    # literal write-capable mode; otherwise MEDIUM.
                    is_read = not opaque and not any(
                        isinstance(a, ast.Constant) and isinstance(a.value, str)
                        and _write_capable_mode(a.value)
                        for a in node.args[:2])
                else:
                    mode_arg = node.args[1] if len(node.args) >= 2 else None
                    is_read = (len(node.args) < 2 and not opaque) or (
                        isinstance(mode_arg, ast.Constant)
                        and not _write_capable_mode(str(mode_arg.value)))
                if is_read:
                    sev = Severity.MEDIUM
                    note = "file read with model-influenced path"
            # SQL built from a constant is fine; f-string or concat is not.
            if sink and pattern in ("execute", "executescript"):
                if node.args and isinstance(node.args[0], ast.Constant):
                    # Collapsed identical branches: constant SQL is safe at either arity.
                    sink = None

            if sink and shell_true:
                sev = Severity.CRITICAL
                note = "subprocess with shell=True"
            elif sink and why and pattern in _LAUNCH_SINK_ARGV_START:
                argv_why = self._launch_argv_taint(node, pattern)
                if argv_why:
                    sev = Severity.CRITICAL
                    note = "process launch with a model-influenced command/argv"
                    why = argv_why

            if sink and (why or shell_true):
                self.findings.append(
                    Finding(
                        severity=sev.value,
                        file=self.path,
                        line=node.lineno,
                        function=self.qualname,
                        sink=pattern,
                        note=note,
                        tainted_by=why or "shell=True (any argument reaches a shell)",
                        snippet=self._snippet(node.lineno),
                    )
                )
        else:
            # Tainted value passed into a local helper: record for one-hop propagation.
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                why = self._taint_reason(arg)
                if why and dotted:
                    self.calls_with_taint.append((dotted.split(".")[-1], why, node.lineno))
                    break

        self.generic_visit(node)


class _ScopeTracer(FunctionTracer):
    """JV-SEC-1001: traces ONE scope (module, class body or function body). Nested function
    and class bodies are not descended into here; they are queued and traced as scopes of their
    own, so every statement is traced exactly once and each finding is reported once.
    Decorators, default values, base classes and class keywords are evaluated in the enclosing
    scope, so they are traced there. A nested function inherits the enclosing function's taint
    as it stands at the definition (closure); a class body and its methods inherit only what
    the class's own enclosing function scope passed in (class scope is not a closure scope);
    module-level taint is not inherited (module globals stay a documented miss)."""

    def __init__(self, *a, inherited: Optional[Dict[str, str]] = None, **k):
        super().__init__(*a, **k)
        self.inherited = dict(inherited or {})
        for name, why in self.inherited.items():
            self.tainted.setdefault(name, why)
        self.nested: List[Tuple[ast.AST, Dict[str, str]]] = []

    def _closure(self) -> Dict[str, str]:
        if isinstance(self.func, ast.Module):
            return {}
        if isinstance(self.func, ast.ClassDef):
            return dict(self.inherited)
        return dict(self.tainted)

    def _defer_scope(self, node: ast.AST) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        if isinstance(node, ast.ClassDef):
            for expr in list(node.bases) + [kw.value for kw in node.keywords]:
                self.visit(expr)
        else:
            args = node.args
            for expr in list(args.defaults) + [d for d in args.kw_defaults if d is not None]:
                self.visit(expr)
        self.nested.append((node, self._closure()))

    visit_FunctionDef = _defer_scope
    visit_AsyncFunctionDef = _defer_scope
    visit_ClassDef = _defer_scope


_MODULE_SCOPE = "<module>"
_UNPARSED_PREFIX = "unparsed: "


def scan_file(path: str) -> Tuple[List[Finding], Dict[str, List[Tuple[str, str, int]]]]:
    findings, taint_calls, _ = _scan_file_scopes(path)
    return findings, taint_calls


def _scan_file_scopes(path: str):
    """scan_file plus the names of the function scopes that enclose a nested scope with a
    CRITICAL/HIGH finding: calling the enclosing function can reach that sink (closure), so the
    one-hop indirect check in scan_repo keeps treating it as a sink function (JV-SEC-1001)."""
    try:
        with open(path, "r", encoding="utf-8-sig") as source:
            src = source.read()
        tree = ast.parse(src, filename=path)
    except (SyntaxError, UnicodeDecodeError, OSError) as exc:
        failure = Finding(Severity.INFO.value, path, 0, "-", "-", f"{_UNPARSED_PREFIX}{exc}", "-", "")
        return [failure], {}, set()

    lines = src.splitlines()
    findings: List[Finding] = []
    taint_calls: Dict[str, List[Tuple[str, str, int]]] = {}
    verified_imports = _verified_imports(tree)
    import_aliases = _import_aliases(tree)
    builtin_open = not any(
        (isinstance(n, ast.Name) and n.id == "open" and isinstance(n.ctx, (ast.Store, ast.Del)))
        or (isinstance(n, ast.arg) and n.arg == "open")
        or (isinstance(n, ast.alias) and (n.asname or n.name.split('.')[0]) in {"open", "*"})
        or (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == "open")
        for n in ast.walk(tree)
    )

    # JV-SEC-1001: scope-aware traversal. The module body, every class body and every function
    # body is traced once, as its own scope (see _ScopeTracer).
    sink_owners: Set[str] = set()
    pending: List[Tuple[ast.AST, str, Dict[str, str], Tuple[str, ...]]] = [
        (tree, _MODULE_SCOPE, {}, ())]
    while pending:
        node, qualname, inherited, owners = pending.pop(0)
        tracer = _ScopeTracer(path, node, lines, qualname, verified_imports, builtin_open,
                              import_aliases, inherited=inherited)
        for stmt in node.body:
            tracer.visit(stmt)
        findings.extend(tracer.findings)
        if tracer.calls_with_taint:
            taint_calls.setdefault(qualname, []).extend(tracer.calls_with_taint)
        if any(f.severity in (Severity.CRITICAL.value, Severity.HIGH.value)
               for f in tracer.findings):
            sink_owners.update(owners)
        inner_owners = owners + ((qualname,) if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)) else ())
        pending.extend((child, child.name, closure, inner_owners)
                       for child, closure in tracer.nested)

    return findings, taint_calls, sink_owners


_SCAN_EXCLUDED_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv", "build", "dist",
    ".worktrees", "03-WORKSPACE-AND-SCRATCH", "05-BACKUP-ARCHIVES",
}
_ROOT_HIDDEN_KEEP = {".claude", ".github"}
_DATED_SCRATCH_DIR = re.compile(r"\..+_20[0-9]{6}(?:_|$)")
# Root-level pytest scratch trees whose names are a flattened temp path, e.g.
# "UsersDELLAppDataLocalTempjarvis_f040_after_..." (review R-f127-fix-r4).
_FLATTENED_TEMP_DIR = re.compile(r"^Users[A-Za-z0-9]*AppDataLocalTemp[A-Za-z0-9_]*_[0-9a-f]{16,}$")
# Runtime scratch named by the repo layout: `workspace/` at the root and
# `01-CORE-ENGINE/workspace/` (review R-f127-fix-r5).
_WORKSPACE_PARENTS = {"01-CORE-ENGINE"}


def _nc(name: str) -> str:
    """Case-normalise a path component the way the host filesystem compares it."""
    return os.path.normcase(name)


def scan_repo(root: str, skip_tests: bool = True) -> List[Finding]:
    root = os.fspath(root)
    root_norm = os.path.normpath(os.path.abspath(root))
    findings: List[Finding] = []
    sink_functions: Set[str] = set()
    all_taint_calls: List[Tuple[str, str, str, int]] = []  # (file, callee, why, line)

    py_files: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # F-127: prune stale descendants, while allowing a directly selected root.
        # Compare normalized paths so a trailing separator in `root` still works.
        dir_abs = os.path.normpath(os.path.abspath(dirpath))
        at_root = dir_abs == root_norm
        dirnames[:] = [
            d for d in dirnames
            if _nc(d) not in {_nc(x) for x in _SCAN_EXCLUDED_DIRS}
            # Root-level hidden directories are scratch/review copies, except the
            # tracked .claude (hooks) and .github trees (review R-f127-fix-r2).
            and not (at_root and d.startswith(".")
                     and _nc(d) not in {_nc(x) for x in _ROOT_HIDDEN_KEEP})
            and not (at_root and _DATED_SCRATCH_DIR.match(d))
            and not (at_root and _FLATTENED_TEMP_DIR.match(d))
            # `workspace/` is runtime scratch only at the repository root (the
            # directory holding 01-CORE-ENGINE) and directly under 01-CORE-ENGINE,
            # whatever directory the scan started from (review R-f127-fix-r6).
            and not (_nc(d) == _nc("workspace")
                     and (os.path.isdir(os.path.join(dirpath, "01-CORE-ENGINE"))
                          or _nc(os.path.basename(dir_abs))
                          in {_nc(x) for x in _WORKSPACE_PARENTS}))
            # .claude/hooks hold active guard scripts and must stay in scope;
            # only .claude/worktrees (agent scratch checkouts) is pruned.
            # Case-normalised so ".CLAUDE" on Windows is treated the same (r4).
            and not (_nc(d) == _nc("worktrees")
                     and _nc(os.path.basename(dir_abs)) == _nc(".claude"))
        ]
        if skip_tests and "tests" in os.path.normpath(dirpath).split(os.sep):
            dirnames.clear()
            continue
        for fn in filenames:
            if fn.endswith(".py"):
                if skip_tests and (fn.startswith("test_") or fn.endswith("_test.py")):
                    continue
                py_files.append(os.path.join(dirpath, fn))

    for path in py_files:
        f, taint_calls, sink_owners = _scan_file_scopes(path)
        findings.extend(f)
        sink_functions.update(f"{path}::{owner}" for owner in sink_owners)
        for fn_name, calls in taint_calls.items():
            for callee, why, line in calls:
                all_taint_calls.append((path, callee, why, line))
        for finding in f:
            if finding.severity in (Severity.CRITICAL.value, Severity.HIGH.value):
                # Qualify by file. Matching bare names repo-wide meant one
                # dangerous execute() made every unrelated execute() call a
                # finding.
                sink_functions.add(f"{finding.file}::{finding.function}")

    # One-hop indirect: tainted value handed to a function that itself reaches a sink.
    for path, callee, why, line in all_taint_calls:
        if f"{path}::{callee}" in sink_functions:
            findings.append(
                Finding(
                    severity=Severity.HIGH.value, file=path, line=line, function="(caller)",
                    sink=f"-> {callee}()", note="tainted value passed to a function that reaches a sink",
                    tainted_by=why, snippet="", indirect=True,
                )
            )

    order = {Severity.CRITICAL.value: 0, Severity.HIGH.value: 1,
             Severity.MEDIUM.value: 2, Severity.INFO.value: 3}
    findings.sort(key=lambda f: (order.get(f.severity, 9), f.file, f.line))
    return findings


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        description="Trace model-controlled data to interpreter sinks.",
        epilog="Exit codes: 0 complete scan with no CRITICAL findings or --help, "
               "1 at least one CRITICAL finding even if the scan is incomplete, "
               "2 usage error (including an invalid root), "
               "3 incomplete scan with no CRITICAL findings. A scan is incomplete "
               "if a selected file could not be read, decoded, or parsed.",
    )
    p.add_argument("root", help="repository root to scan")
    p.add_argument("--json", action="store_true", help="emit JSON")
    p.add_argument("--include-tests", action="store_true")
    a = p.parse_args(argv)

    if not os.path.isdir(a.root):
        print(f"not a directory: {a.root}", file=sys.stderr)
        return 2

    findings = scan_repo(a.root, skip_tests=not a.include_tests)
    critical = [f for f in findings if f.severity == Severity.CRITICAL.value]
    high = [f for f in findings if f.severity == Severity.HIGH.value]
    unparsed_count = sum(
        f.severity == Severity.INFO.value and f.note.startswith(_UNPARSED_PREFIX)
        for f in findings
    )

    if a.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        if not findings:
            print("No candidate interpreter paths found.")
        for f in findings:
            tag = " (indirect)" if f.indirect else ""
            print(f"[{f.severity}]{tag} {f.file}:{f.line} in {f.function}()")
            print(f"    sink:     {f.sink}  ({f.note})")
            print(f"    tainted:  {f.tainted_by}")
            if f.snippet:
                print(f"    source:   {f.snippet}")
            print()
        print("-" * 68)
        print(f"CRITICAL: {len(critical)}   HIGH: {len(high)}   total: {len(findings)}")
        if critical:
            print("\nSTOP. The ordering document is explicit: if an unconstrained")
            print("interpreter path exists, halt the rest of the remediation and fix it.")
        elif not unparsed_count:
            print("\nNo CRITICAL findings. This is EVIDENCE, NOT PROOF: the tracer")
            print("cannot follow dynamic dispatch, taint through self attributes, or")
            print("values resolved from config at runtime. Read the executor by hand.")
    if unparsed_count:
        print(f"INCOMPLETE SCAN: could not read, decode, or parse {unparsed_count} Python file(s).",
              file=sys.stderr if a.json else sys.stdout)
    if critical:
        return 1
    return 3 if unparsed_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
