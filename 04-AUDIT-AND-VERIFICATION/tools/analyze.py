"""Consumer resolution + entry points from index.json. Read-only; writes into the audit dir."""
import json
import os
from collections import defaultdict

A = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
idx = json.load(open(os.path.join(A, "index.json"), encoding="utf-8"))
R = idx["records"]
MODS = idx["modules"]  # module -> path


def owning_module(name):
    """Longest tracked module prefix of an imported dotted name."""
    parts = name.split(".")
    for i in range(len(parts), 0, -1):
        m = ".".join(parts[:i])
        if m in MODS:
            return m
    return None


imports = defaultdict(set)      # path -> set(paths it imports)
importers = defaultdict(set)    # path -> set(paths importing it)
for p, r in R.items():
    if not p.endswith(".py"):
        continue
    names = list(r.get("imports", []))
    for fi in r.get("from_imports", []):
        names.append(fi["module"])
        for n in fi["names"]:
            names.append(f'{fi["module"]}.{n}')
    for n in names:
        m = owning_module(n) if n else None
        if m and MODS[m] != p:
            imports[p].add(MODS[m])
            importers[MODS[m]].add(p)

# non-import references
dashm_refs = defaultdict(set)   # target path -> referencing files
path_refs = defaultdict(set)
str_refs = defaultdict(set)
mp_refs = defaultdict(set)
basename_index = defaultdict(list)
for p in R:
    basename_index[os.path.basename(p)].append(p)
for p, r in R.items():
    for m in r.get("dashm", []):
        t = owning_module(m)
        if t:
            dashm_refs[MODS[t]].add(p)
    for ref in r.get("path_refs", []):
        cands = [ref] if ref in R else basename_index.get(os.path.basename(ref), [])
        if len(cands) == 1 and cands[0] != p:
            path_refs[cands[0]].add(p)
    for s in r.get("str_modules", []):
        t = owning_module(s)
        if t and MODS[t] != p:
            str_refs[MODS[t]].add(p)
    for s in r.get("monkeypatch_targets", []):
        t = owning_module(s)
        if t and MODS[t] != p:
            mp_refs[MODS[t]].add(p)


def kind(p):
    if p.startswith("tests/") or "/tests/" in p or os.path.basename(p).startswith("test_"):
        return "test"
    return "src"


out = {}
for p, r in R.items():
    if not p.endswith(".py"):
        continue
    imp = importers.get(p, set())
    out[p] = {
        "module": r.get("module"),
        "kind": kind(p),
        "lines": r.get("lines"),
        "docstring": r.get("docstring"),
        "imports_local": sorted(imports.get(p, set())),
        "imported_by_src": sorted(x for x in imp if kind(x) == "src"),
        "imported_by_test": sorted(x for x in imp if kind(x) == "test"),
        "dashm_by": sorted(dashm_refs.get(p, set())),
        "path_ref_by": sorted(path_refs.get(p, set())),
        "strmod_by": sorted(str_refs.get(p, set())),
        "monkeypatch_by": sorted(mp_refs.get(p, set())),
        "main_guard": r.get("has_main_guard"),
        "subprocess": r.get("subprocess"),
        "dynamic": r.get("dynamic"),
        "defs": r.get("defs"), "classes": r.get("classes"),
    }

non_py_refs = {p: sorted(path_refs.get(p, set())) for p in R if not p.endswith(".py")}
json.dump({"py": out, "non_py_refs": non_py_refs}, open(os.path.join(A, "graph.json"), "w", encoding="utf-8"), indent=1)

# quick console summary
src = {p: v for p, v in out.items() if v["kind"] == "src"}
print("src modules:", len(src), " test modules:", len(out) - len(src))
print("\n== src modules with NO src importers (by other evidence) ==")
for p, v in sorted(src.items()):
    if not v["imported_by_src"] and not p.endswith("__init__.py"):
        print(f"{p:55} tests={len(v['imported_by_test']):2} -m={len(v['dashm_by']):2} pathref={len(v['path_ref_by']):3} str={len(v['strmod_by'])} main={v['main_guard']}")
print("\n== entry points (main guard or -m referenced) ==")
for p, v in sorted(out.items()):
    if v["main_guard"] or v["dashm_by"]:
        print(f"{p:55} main={v['main_guard']} -m_refs={len(v['dashm_by'])}")
