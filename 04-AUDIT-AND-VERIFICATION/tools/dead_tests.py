"""Dead / vacuous test detection. Static only."""
import ast
import json
import os

A = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = r"C:\Users\<user>\Downloads\jarvis-h0"
R = json.load(open(os.path.join(A, "index.json"), encoding="utf-8"))["records"]
tests = sorted(p for p in R if p.endswith(".py") and (p.startswith("tests/") or "/tests/" in p))
res = {"unconditional_skip": [], "skipif": [], "xfail": [], "no_assertion": [], "live_marked": [], "test_count": 0}

for p in tests:
    src = open(os.path.join(REPO, p.replace("/", os.sep)), encoding="utf-8").read()
    tree = ast.parse(src)
    helpers_that_assert = set()
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and not n.name.startswith("test"):
            if any(isinstance(x, ast.Assert) or (isinstance(x, ast.Call) and "raises" in ast.unparse(x.func)) for x in ast.walk(n)):
                helpers_that_assert.add(n.name)
    module_marks = [ast.unparse(n.value) for n in tree.body if isinstance(n, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in n.targets)]
    for n in ast.walk(tree):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) or not n.name.startswith("test"):
            continue
        res["test_count"] += 1
        decos = [ast.unparse(d) for d in n.decorator_list] + module_marks
        rec = {"path": p, "line": n.lineno, "test": n.name}
        for d in decos:
            if "mark.skip(" in d or d.endswith("mark.skip"):
                res["unconditional_skip"].append({**rec, "mark": d[:120]})
            elif "skipif" in d:
                res["skipif"].append({**rec, "mark": d[:120]})
            elif "xfail" in d:
                res["xfail"].append({**rec, "mark": d[:120]})
            if "mark.live" in d:
                res["live_marked"].append(rec)
        body_nodes = list(ast.walk(n))
        has_assert = any(isinstance(x, ast.Assert) for x in body_nodes)
        has_raises = any(isinstance(x, (ast.With, ast.AsyncWith)) and "raises" in ast.unparse(x.items[0].context_expr) for x in body_nodes
                         if isinstance(x, (ast.With, ast.AsyncWith)) and x.items)
        calls = {x.func.id for x in body_nodes if isinstance(x, ast.Call) and isinstance(x.func, ast.Name)}
        attr_calls = {ast.unparse(x.func) for x in body_nodes if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute)}
        uses_helper = bool(calls & helpers_that_assert)
        explicit_fail = any("pytest.fail" in c or "pytest.skip" in c or ".assert" in c for c in attr_calls)
        if not (has_assert or has_raises or uses_helper or explicit_fail):
            res["no_assertion"].append({**rec, "calls": sorted(calls)[:6]})
        # runtime pytest.skip() at top of body without condition
        if n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Call) \
                and "pytest.skip" in ast.unparse(n.body[0].value.func):
            res["unconditional_skip"].append({**rec, "mark": "pytest.skip() as first statement"})

json.dump(res, open(os.path.join(A, "dead_tests.json"), "w", encoding="utf-8"), indent=1)
print("test functions:", res["test_count"])
for k in ("unconditional_skip", "skipif", "xfail", "live_marked", "no_assertion"):
    print(f"{k:20} {len(res[k])}")
for x in res["unconditional_skip"] + res["no_assertion"]:
    print("  ", x)
