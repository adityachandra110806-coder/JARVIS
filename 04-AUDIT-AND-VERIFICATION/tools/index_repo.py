"""Static, read-only indexer for the JARVIS H0 audit.

Reads files as text; parses Python with `ast`; never imports or executes
repository code. Writes only into the audit directory.
"""
import ast
import json
import os
import re
import sys

REPO = r"C:\Users\<user>\Downloads\jarvis-h0"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "index.json")

tracked = [f for f in open(os.path.join(os.path.dirname(OUT), "baseline", "tracked.z"), "rb")
           .read().decode("utf-8").split("\0") if f]


def modname(path):
    if not path.endswith(".py"):
        return None
    p = path[:-3].replace("/", ".")
    if p.endswith(".__init__"):
        p = p[: -len(".__init__")]
    return p


MODS = {modname(f): f for f in tracked if f.endswith(".py")}
STEMS = {}
for f in tracked:
    STEMS.setdefault(os.path.basename(f), []).append(f)

PATH_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.(?:py|md|json|jsonl|yaml|yml|ini|sh|cjs|rules|txt|log))")
DASHM_RE = re.compile(r"python[0-9.]*(?:\.exe)?\s+-m\s+([\w.]+)")
SECRET_KEY_RE = re.compile(r"\b([A-Z0-9_]*(?:API_KEY|TOKEN|PASSWORD|SECRET)[A-Z0-9_]*)\s*[=:]")


def resolve_relative(module, level, cur):
    base = cur.split(".")
    pkg = base[:-1] if not MODS.get(cur, "").endswith("__init__.py") else base
    if level > 1:
        pkg = pkg[: len(pkg) - (level - 1)]
    return ".".join(pkg + ([module] if module else []))


def py_info(path, src):
    info = {"imports": [], "from_imports": [], "defs": [], "classes": [], "constants": [],
            "has_main_guard": False, "dynamic": [], "subprocess": False, "str_modules": [],
            "monkeypatch_targets": [], "parse_error": None, "lines": src.count("\n") + 1,
            "docstring": None}
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        info["parse_error"] = str(e)
        return info
    ds = ast.get_docstring(tree)
    info["docstring"] = (ds or "").strip().split("\n")[0][:200] if ds else None
    cur = modname(path)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            info["defs"].append(node.name)
        elif isinstance(node, ast.ClassDef):
            info["classes"].append(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id.isupper():
                    info["constants"].append(t.id)
        elif isinstance(node, ast.If):
            t = node.test
            if (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == "__name__"):
                info["has_main_guard"] = True
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                info["imports"].append(a.name)
        elif isinstance(node, ast.ImportFrom):
            m = node.module or ""
            if node.level:
                m = resolve_relative(node.module, node.level, cur)
            info["from_imports"].append({"module": m, "names": [a.name for a in node.names]})
        elif isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name in ("import_module", "__import__", "spec_from_file_location", "run_module", "run_path"):
                info["dynamic"].append(name)
            if name in ("run", "Popen", "call", "check_call", "check_output") and isinstance(fn, ast.Attribute) \
                    and getattr(fn.value, "id", "") == "subprocess":
                info["subprocess"] = True
            if name in ("setattr", "setitem") and isinstance(fn, ast.Attribute) and node.args:
                a0 = node.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    info["monkeypatch_targets"].append(a0.value)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            for mm in DASHM_RE.findall(v):
                info["str_modules"].append(mm)
            if re.fullmatch(r"[a-z_]+(\.[a-z_0-9]+)+", v) and v.split(".")[0] in {"core", "security", "capabilities", "infrastructure", "tools", "tests"}:
                info["str_modules"].append(v)
    return info


records = {}
for f in tracked:
    full = os.path.join(REPO, f.replace("/", os.sep))
    rec = {"path": f, "ext": os.path.splitext(f)[1].lower(), "size": os.path.getsize(full),
           "top": f.split("/")[0] if "/" in f else "(root)"}
    try:
        raw = open(full, "rb").read()
        src = raw.decode("utf-8")
    except UnicodeDecodeError:
        rec["binary"] = True
        records[f] = rec
        continue
    rec["path_refs"] = sorted(set(PATH_RE.findall(src)) - {f})[:400]
    rec["dashm"] = sorted(set(DASHM_RE.findall(src)))
    rec["secret_keys"] = sorted(set(SECRET_KEY_RE.findall(src)))
    if f.endswith(".py"):
        rec["module"] = modname(f)
        rec.update(py_info(f, src))
    elif f.endswith(".md"):
        heads = [l.strip() for l in src.splitlines() if l.startswith("#")]
        rec["headings"] = heads[:40]
        rec["n_headings"] = len(heads)
        rec["lines"] = src.count("\n") + 1
    else:
        rec["lines"] = src.count("\n") + 1
    records[f] = rec

json.dump({"tracked": tracked, "modules": MODS, "records": records}, open(OUT, "w", encoding="utf-8"), indent=1)
print(f"indexed {len(records)} files -> {OUT}")
print("python modules:", len(MODS), " parse errors:", sum(1 for r in records.values() if r.get("parse_error")))
print("binary:", sum(1 for r in records.values() if r.get("binary")))
