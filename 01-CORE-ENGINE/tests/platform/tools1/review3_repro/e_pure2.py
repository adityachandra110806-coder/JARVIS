import os, pathlib, shutil, tempfile, sys
res = []
os.makedirs("t/a/b", exist_ok=True)
open("t/a/b/f.txt", "w").write("x")
def tryit(label, fn):
    try:
        r = fn()
        res.append(f"{label}: OK {r}")
    except Exception as e:
        res.append(f"{label}: FAILED {type(e).__name__} {e}")
tryit("os.walk", lambda: len(list(os.walk("t"))))
tryit("pathlib.walk", lambda: len(list(pathlib.Path("t").walk())))
tryit("shutil.rmtree", lambda: shutil.rmtree("t"))
def td():
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "x"), "w").write("1")
        os.makedirs(os.path.join(d, "s", "t"))
    return os.path.exists(d)
tryit("TemporaryDirectory", td)
outside = sys.argv[1] if len(sys.argv) > 1 else None
if outside:
    tryit("os.walk outside", lambda: list(os.walk(outside)))
    tryit("pathlib.walk outside", lambda: list(pathlib.Path(outside).walk()))
    tryit("shutil.rmtree outside", lambda: shutil.rmtree(outside))
    tryit("rmtree outside (Path)", lambda: shutil.rmtree(pathlib.Path(outside)))
tryit("import asyncio", lambda: __import__("asyncio").__name__)
def coro():
    import types
    @types.coroutine
    def g():
        yield 1
    return bool(g.__code__.co_flags & 0x100)
tryit("types.coroutine", coro)
print("\n".join(res))
