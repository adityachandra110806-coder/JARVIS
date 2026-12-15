"""Deep static dead-code scanner. Reads repo files as text; never imports them."""
import ast
import json
import os
import re
from collections import defaultdict

A = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = r"C:\Users\<user>\Downloads\jarvis-h0"
idx = json.load(open(os.path.join(A, "index.json"), encoding="utf-8"))
R = idx["records"]
PY = sorted(p for p in R if p.endswith(".py"))
TEXT = {p: open(os.path.join(REPO, p.replace("/", os.sep)), encoding="utf-8").read() for p in R}
ALLTEXT_PY = {p: TEXT[p] for p in PY}


def is_test(p):
    return p.startswith("tests/") or "/tests/" in p


def word(name):
    return re.compile(r"\b" + re.escape(name) + r"\b")


def mentions_elsewhere(name, p, pool):
    pat = word(name)
    return [q for q in pool if q != p and pat.search(pool[q])]


out = defaultdict(list)

for p in PY:
    src = TEXT[p]
    tree = ast.parse(src)
    lines = src.splitlines()
    loaded = set()
    attr_loaded = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Load, ast.Del)):
            loaded.add(n.id)
        elif isinstance(n, ast.Attribute):
            attr_loaded.add(n.attr)
            # dotted module use: os.path -> base name 'os'
    strings = " ".join(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    all_names = set()
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, (ast.List, ast.Tuple)):
                    for e in t.elts:
                        if isinstance(e, ast.Constant):
                            pass
                if isinstance(t, ast.Name) and t.id == "__all__" and isinstance(n.value, (ast.List, ast.Tuple)):
                    all_names |= {e.value for e in n.value.elts if isinstance(e, ast.Constant)}

    # A. unused imports (module scope and function scope)
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            if isinstance(n, ast.ImportFrom) and n.module == "__future__":
                continue
            for a in n.names:
                if a.name == "*":
                    continue
                bound = a.asname or a.name.split(".")[0]
                if bound in loaded or bound in all_names:
                    continue
                if p.endswith("__init__.py"):
                    continue
                # re-export used by other modules via `from p import bound`?
                mod = R[p].get("module")
                reexported = mod and any(re.search(r"from\s+" + re.escape(mod) + r"\s+import[^\n]*\b" + re.escape(bound) + r"\b", ALLTEXT_PY[q]) for q in PY if q != p)
                if bound in strings:
                    continue
                out["A_unused_import"].append({"path": p, "line": n.lineno, "name": bound,
                                               "stmt": lines[n.lineno - 1].strip()[:120],
                                               "reexported_elsewhere": bool(reexported)})

    # B. unused module-level constants / assignments
    for n in tree.body:
        targets = []
        if isinstance(n, ast.Assign):
            targets = [t.id for t in n.targets if isinstance(t, ast.Name)]
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            targets = [n.target.id]
        for t in targets:
            if t.startswith("__") or t in all_names:
                continue
            internal = t in loaded
            ext = mentions_elsewhere(t, p, ALLTEXT_PY)
            if not internal and not ext:
                out["B_unused_module_constant"].append({"path": p, "line": n.lineno, "name": t,
                                                        "stmt": lines[n.lineno - 1].strip()[:120],
                                                        "doc_mentions": len(mentions_elsewhere(t, p, TEXT))})

    # C. methods never referenced anywhere
    for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        bases = [ast.unparse(b) for b in cls.bases]
        for m in cls.body:
            if not isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            nm = m.name
            if nm.startswith("__") and nm.endswith("__"):
                continue
            if nm.startswith("test") or nm.startswith(("do_", "log_message", "setUp", "tearDown", "handle", "visit_", "generic_visit")):
                continue
            decos = [ast.unparse(d) for d in m.decorator_list]
            if any("fixture" in d or "abstract" in d or "overload" in d for d in decos):
                continue
            used_internally = nm in attr_loaded or nm in loaded
            ext = mentions_elsewhere(nm, p, ALLTEXT_PY)
            if not used_internally and not ext and nm not in strings:
                out["C_unreferenced_method"].append({"path": p, "line": m.lineno, "class": cls.name,
                                                     "method": nm, "bases": bases, "decorators": decos,
                                                     "doc_mentions": len(mentions_elsewhere(nm, p, TEXT))})

    # D. unreachable statements after terminal statements
    TERMINAL = (ast.Return, ast.Raise, ast.Continue, ast.Break)
    for n in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(n, field, None)
            if not isinstance(block, list):
                continue
            for i, st in enumerate(block[:-1]):
                if isinstance(st, TERMINAL):
                    nxt = block[i + 1]
                    out["D_unreachable_after_terminal"].append({"path": p, "line": nxt.lineno,
                                                                "after": type(st).__name__,
                                                                "stmt": lines[nxt.lineno - 1].strip()[:120]})
                    break
        if isinstance(n, ast.ExceptHandler):
            pass

    # E. constant-false branches
    for n in ast.walk(tree):
        if isinstance(n, (ast.If, ast.While)) and isinstance(n.test, ast.Constant) and not n.test.value:
            out["E_constant_false_branch"].append({"path": p, "line": n.lineno, "stmt": lines[n.lineno - 1].strip()[:120]})

    # F. duplicate definitions in the same scope (later one shadows earlier)
    for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        seen = {}
        for n in scope.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                decos = [ast.unparse(d) for d in n.decorator_list]
                if any(d.endswith((".setter", ".deleter", "overload")) or "register" in d for d in decos):
                    continue
                if n.name in seen:
                    out["F_shadowed_definition"].append({"path": p, "first_line": seen[n.name], "line": n.lineno,
                                                         "name": n.name, "scope": getattr(scope, "name", "<module>")})
                seen[n.name] = n.lineno

    # G/H. tests: unused fixtures and helpers
    if is_test(p) or os.path.basename(p) == "conftest.py":
        for n in tree.body:
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) or n.name.startswith("test"):
                continue
            decos = [ast.unparse(d) for d in n.decorator_list]
            is_fixture = any("fixture" in d for d in decos)
            autouse = any("autouse=True" in d for d in decos)
            if autouse:
                continue
            pool = {q: ALLTEXT_PY[q] for q in PY if is_test(q)}
            internal_refs = len(word(n.name).findall(src)) - 1
            ext = mentions_elsewhere(n.name, p, pool)
            if internal_refs <= 0 and not ext:
                key = "G_unused_fixture" if is_fixture else "H_unused_test_helper"
                out[key].append({"path": p, "line": n.lineno, "name": n.name})

    # I. unused locals (assigned, never loaded) and J. unused params of private functions
    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        stores, loads = {}, set()
        nonlocal_global = set()
        for n in ast.walk(fn):
            if isinstance(n, (ast.Global, ast.Nonlocal)):
                nonlocal_global |= set(n.names)
            if isinstance(n, ast.Name):
                if isinstance(n.ctx, ast.Store):
                    stores.setdefault(n.id, n.lineno)
                else:
                    loads.add(n.id)
        # names used by nested functions count as loads (already walked)
        for nm, ln in stores.items():
            if nm.startswith("_") or nm in loads or nm in nonlocal_global:
                continue
            out["I_unused_local"].append({"path": p, "line": ln, "function": fn.name, "name": nm})
        if fn.name.startswith("_") and not fn.name.startswith("__"):
            params = [a.arg for a in fn.args.args + fn.args.kwonlyargs] + \
                     ([fn.args.vararg.arg] if fn.args.vararg else []) + ([fn.args.kwarg.arg] if fn.args.kwarg else [])
            for a in params:
                if a in ("self", "cls") or a.startswith("_") or a in loads:
                    continue
                out["J_unused_param_private_fn"].append({"path": p, "line": fn.lineno, "function": fn.name, "param": a})

    # L. commented-out code (heuristic: a comment line whose body parses as a real statement)
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if not s.startswith("#") or s.startswith("#!") or "noqa" in s or "type:" in s:
            continue
        body = s.lstrip("#").strip()
        if len(body) < 6 or body.endswith(":") and not body.startswith(("def ", "class ", "if ", "for ", "while ", "with ", "try")):
            continue
        if re.match(r"^(import |from \S+ import |def |class |return |raise |[A-Za-z_][\w.]*\s*=[^=]|[A-Za-z_][\w.]*\(.*\)$|assert |print\()", body):
            try:
                ast.parse(body if not body.endswith(":") else body + " pass")
                out["L_commented_out_code"].append({"path": p, "line": i, "text": body[:110]})
            except SyntaxError:
                pass

    # N. TODO/FIXME/XXX/HACK markers
    for i, line in enumerate(lines, 1):
        m = re.search(r"#.*\b(TODO|FIXME|XXX|HACK)\b", line)
        if m:
            out["N_todo_marker"].append({"path": p, "line": i, "text": line.strip()[:120]})

# K. orphan non-code files: never referenced by path or basename from any other tracked file
for p in R:
    if p.endswith(".py"):
        continue
    base = os.path.basename(p)
    refs = [q for q in TEXT if q != p and (p in TEXT[q] or base in TEXT[q])]
    if not refs:
        out["K_orphan_noncode_file"].append({"path": p, "size": R[p]["size"]})

json.dump(out, open(os.path.join(A, "deadcode_deep.json"), "w", encoding="utf-8"), indent=1)
for k in sorted(out):
    src_n = sum(1 for x in out[k] if not is_test(x["path"]) and not x["path"].startswith("campaigns/"))
    print(f"{k:32} total={len(out[k]):4}  src={src_n:4}")
