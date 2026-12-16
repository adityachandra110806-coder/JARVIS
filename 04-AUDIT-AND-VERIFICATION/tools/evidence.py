import json, os, re, collections
A=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); REPO=r"C:\Users\<user>\Downloads\jarvis-h0"
idx=json.load(open(os.path.join(A,"index.json"),encoding="utf-8")); R=idx["records"]
g=json.load(open(os.path.join(A,"graph.json"),encoding="utf-8"))["py"]
reach=json.load(open(os.path.join(A,"reach.json")))["reach"]
print("== PROD modules"); print(" ", " ".join(sorted(p for p,v in reach.items() if v=="PROD")))
# duplicate top-level function names across src modules (private helpers)
d=collections.defaultdict(list)
for p,v in g.items():
    if v["kind"]!="src" or p.startswith("campaigns/"): continue
    for f in v["defs"] or []: d[f].append(p)
print("\n== function names defined in >=2 src modules")
for f,ps in sorted(d.items(), key=lambda x:-len(x[1])):
    if len(ps)>=2 and f not in ("main",): print(f"  {f:32} {len(ps)}  {', '.join(ps)}")
# docs referencing non-existent paths
tracked=set(R); base=collections.defaultdict(list)
for p in tracked: base[os.path.basename(p)].append(p)
print("\n== referenced .py/.yaml paths that do not exist in the tree (top referrers)")
missing=collections.defaultdict(set)
for p,r in R.items():
    for ref in r.get("path_refs",[]):
        if ref.endswith((".py",".yaml",".yml",".json",".ini",".sh")) and "/" in ref and ref not in tracked and not base.get(os.path.basename(ref)):
            if not ref.startswith(("http","/","..")): missing[ref].add(p)
for ref,ps in sorted(missing.items(), key=lambda x:-len(x[1]))[:40]:
    print(f"  {ref:55} referenced by {len(ps)} (e.g. {sorted(ps)[0]})")
# governance mention counts
gov=open(os.path.join(REPO,"FINDINGS.md"),encoding="utf-8").read(); hand=open(os.path.join(REPO,"HANDOVER.md"),encoding="utf-8").read()
cnt={p:(gov.count(p),hand.count(p)) for p in g if g[p]["kind"]=="src" and not p.startswith("campaigns/")}
json.dump({"dupe_defs":{f:ps for f,ps in d.items() if len(ps)>=2},"missing_refs":{k:sorted(v) for k,v in missing.items()},"gov_counts":cnt},open(os.path.join(A,"evidence.json"),"w"),indent=1)
print("\n== governance mentions (FINDINGS, HANDOVER) for TEST-ONLY/NONE modules")
for p,v in reach.items():
    if v in ("TEST-ONLY","NONE"): print(f"  {p:45} F={cnt[p][0]:3} H={cnt[p][1]:4}")
print("\n== root-level tracked files"); print(" ", "\n  ".join(sorted(p for p in R if "/" not in p)))
print("\n== .campaign/ vs campaigns/ dirs")
print("  .campaign:", sorted({p.split('/')[1] for p in R if p.startswith('.campaign/')}))
print("  campaigns:", sorted({p.split('/')[1] for p in R if p.startswith('campaigns/')}))
