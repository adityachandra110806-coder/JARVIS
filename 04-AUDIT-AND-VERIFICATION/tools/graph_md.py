import json, os, collections
A=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
G=json.load(open(os.path.join(A,"graph.json"),encoding="utf-8"))["py"]
reach=json.load(open(os.path.join(A,"reach.json")))["reach"]
L=["# IMPORT_GRAPH","","Static import graph over tracked Python (AST; relative imports resolved; `from x import y` credited to the owning tracked module). Baseline HEAD `3433984`. Confidence HIGH for static edges; dynamic loading (subprocess of worker scripts, `python -m`) is listed separately in ENTRY_POINTS.md.","",
"## Layer-level edges (src only, count of module->module edges)",""]
def layer(p): return p.split("/")[0]
E=collections.Counter()
for p,v in G.items():
    if v["kind"]!="src" or p.startswith("campaigns/"): continue
    for q in v["imports_local"]:
        if G[q]["kind"]=="src": E[(layer(p),layer(q))]+=1
L+=["| from \ to | count |","|---|---|"]+[f"| {a} -> {b} | {n} |" for (a,b),n in sorted(E.items())]
back=[(a,b) for (a,b) in E if a in ("core","security","infrastructure") and b=="capabilities"]
L+=["",f"Kernel -> capabilities edges: {'NONE (kernel does not depend on the product layer)' if not back else back}",""]
L+=["## Per-module (src)","","| Module | Reach | Imports (local) | Imported by (src) | Imported by (tests) |","|---|---|---|---|---|"]
for p in sorted(G):
    v=G[p]
    if v["kind"]!="src" or p.startswith("campaigns/"): continue
    f=lambda xs: ", ".join(x.rsplit('/',1)[-1].replace('.py','') for x in xs) or "-"
    L.append(f"| `{p}` | {reach.get(p,'-')} | {f(v['imports_local'])} | {f(v['imported_by_src'])} | {len(v['imported_by_test'])} |")
# cycles
adj={p:[q for q in v["imports_local"] if G[q]["kind"]=="src"] for p,v in G.items() if v["kind"]=="src"}
cycles=[];state={}
def dfs(u,stack):
    state[u]=1;stack.append(u)
    for w in adj.get(u,[]):
        if state.get(w)==1: cycles.append(stack[stack.index(w):]+[w])
        elif not state.get(w): dfs(w,stack)
    stack.pop();state[u]=2
for u in adj:
    if not state.get(u): dfs(u,[])
L+=["","## Import cycles (src)",""]+([f"- {' -> '.join(c)}" for c in cycles] or ["None found (static)."])
open(os.path.join(A,"IMPORT_GRAPH.md"),"w",encoding="utf-8").write("\n".join(L)+"\n")
print("edges:",dict(E)); print("cycles:",cycles)
for p in ["core/route_entrypoint.py","core/bootstrap.py","core/reconciliation_sweep.py","core/coordinator.py","core/event_taxonomy_checker.py","tools/interpreter_trace.py","capabilities/cross_device_sync_server.py","capabilities/demo_harness.py","capabilities/memory_documents_integration_harness.py","capabilities/scheduling_demo.py","core/__init__.py"]:
    print(p, "-m by:", G[p]["dashm_by"])
