import ast, sys
REPO=r"C:\Users\<user>\Downloads\jarvis-h0"
pairs={"resource_key_for":["core/campaign_registration.py","core/coordinator.py","core/eligibility_streak.py"],
       "payload_hash":["core/decision_ledger.py","core/idempotency.py"],
       "_excerpt":["capabilities/local_dispatcher.py","core/codex_cli_dispatcher.py"],
       "_is_ancestor":["capabilities/local_dispatcher.py","core/codex_cli_dispatcher.py"]}
for fn,ps in pairs.items():
    bodies={}
    for p in ps:
        t=ast.parse(open(REPO+"\\"+p.replace("/","\\"),encoding="utf-8").read())
        for n in t.body:
            if isinstance(n,ast.FunctionDef) and n.name==fn:
                b=n.body[1:] if n.body and isinstance(n.body[0],ast.Expr) and isinstance(n.body[0].value,ast.Constant) else n.body
                bodies[p]=(ast.dump(ast.Module(body=b,type_ignores=[])), ast.unparse(n.args), n.lineno, ast.unparse(ast.Module(body=b,type_ignores=[]))[:160].replace("\n"," | "))
    same=len({v[0] for v in bodies.values()})==1
    print(f"{fn}: {'IDENTICAL bodies' if same else 'DIFFERENT bodies'}")
    for p,v in bodies.items(): print(f"   {p}:{v[2]} ({v[1]}) -> {v[3]}")
