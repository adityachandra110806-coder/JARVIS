import json, os
A=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
g=json.load(open(os.path.join(A,"graph.json"),encoding="utf-8"))["py"]
entries={"core/route_entrypoint.py","core/bootstrap.py","core/reconciliation_sweep.py","core/coordinator.py","core/event_taxonomy_checker.py","tools/interpreter_trace.py","capabilities/cross_device_sync_server.py","capabilities/demo_harness.py","capabilities/memory_documents_integration_harness.py","capabilities/scheduling_demo.py"}
def reach(starts):
    seen=set(); st=list(starts)
    while st:
        p=st.pop()
        if p in seen: continue
        seen.add(p); st+= [q for q in g[p]["imports_local"] if g[q]["kind"]=="src"]
    return seen
prod={"core/route_entrypoint.py","core/bootstrap.py","core/reconciliation_sweep.py"}
R_prod=reach(prod); R_all=reach(entries)
src=sorted(p for p,v in g.items() if v["kind"]=="src" and not p.startswith("campaigns/"))
res={}
for p in src:
    res[p]="PROD" if p in R_prod else ("ENTRY/DEMO" if p in R_all else ("TEST-ONLY" if g[p]["imported_by_test"] else "NONE"))
json.dump({"prod_entries":sorted(prod),"all_entries":sorted(entries),"reach":res},open(os.path.join(A,"reach.json"),"w"),indent=1)
from collections import Counter
print(Counter(res.values()))
for k in ("ENTRY/DEMO","TEST-ONLY","NONE"):
    print("\n==",k); [print("  ",p, len(g[p]["imported_by_test"]),"tests;", g[p]["lines"],"lines") for p,v in res.items() if v==k]
