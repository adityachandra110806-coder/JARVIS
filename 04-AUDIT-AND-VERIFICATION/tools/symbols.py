import json, os, re
A=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); REPO=r"C:\Users\<user>\Downloads\jarvis-h0"
idx=json.load(open(os.path.join(A,"index.json"),encoding="utf-8")); R=idx["records"]
G=json.load(open(os.path.join(A,"graph.json"),encoding="utf-8"))["py"]
texts={p:open(os.path.join(REPO,p.replace("/",os.sep)),encoding="utf-8").read() for p in R}
out=[]
for p,v in G.items():
    if v["kind"]!="src" or p.startswith("campaigns/"): continue
    own=texts[p]
    for name in (v["defs"] or [])+(v["classes"] or []):
        if name in ("main",) or name.startswith("__"): continue
        pat=re.compile(r"\b"+re.escape(name)+r"\b")
        internal=len(pat.findall(own))-1
        ext=[q for q in texts if q!=p and pat.search(texts[q])]
        code_ext=[q for q in ext if q.endswith(".py")]
        if not code_ext:
            out.append((p,name,internal,len(ext)))
json.dump(out,open(os.path.join(A,"symbols.json"),"w"),indent=1)
for p,n,i,e in sorted(out): print(f"{p:45} {n:40} internal_uses={i:2} doc_mentions={e}")
