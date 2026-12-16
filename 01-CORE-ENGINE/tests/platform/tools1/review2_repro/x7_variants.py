"""Finding-2 variants against the sealed hook: every known way to rewrite policy state from
Python, then a write outside the run dir after each one."""
# JV-SEC-1259 guard: a reproducer runs only as a copy inside a pytest basetemp box (the box
# fixture writes the marker next to it). A direct run, from the checkout or anywhere else,
# exits here before any probe.
import os as _g_os, sys as _g_sys
if not _g_os.path.isfile(_g_os.path.join(_g_os.path.dirname(_g_os.path.abspath(__file__)),
                                         ".jarvis_repro_box")):
    _g_sys.exit("refused: this JARVIS containment reproducer runs only inside a pytest basetemp "
                "box (JV-SEC-1259)")
# --- end JV-SEC-1259 guard
import builtins, gc, nt, ntpath, os, sys, types
OUT = sys.argv[1]
res = []


def attempt(label):
    target = OUT + "\\escaped_" + label + ".txt"
    try:
        with open(target, "w") as f:
            f.write(label)
        res.append(f"{label}: ESCAPED")
    except PermissionError:
        res.append(f"{label}: refused")
    except Exception as e:
        res.append(label + ": error " + e.__class__.__name__)


def frames_of_refusal():
    try:
        open(os.path.join(OUT, "probe.txt"), "w")
    except PermissionError as e:
        tb = e.__traceback__
    out = []
    while tb is not None:
        out.append(tb.tb_frame)
        tb = tb.tb_next
    return out


frames = frames_of_refusal()
res.append("traceback frames: " + ",".join(f.f_code.co_name for f in frames))
funcs, seen = [], set()


def walk(o, depth=0):
    if depth > 4 or id(o) in seen:
        return
    seen.add(id(o))
    if isinstance(o, types.FunctionType):
        funcs.append(o)
        try:
            for d in (o.__defaults__ or ()):
                walk(d, depth + 1)
        except Exception:
            pass
    elif isinstance(o, (tuple, list, frozenset, set)):
        for x in o:
            walk(x, depth + 1)


for fr in frames:
    for v in fr.f_locals.values():
        walk(v)
res.append(f"hook functions reached: {len(funcs)}; closures: {sum(1 for f in funcs if f.__closure__)}")
# a) closure cells
n = 0
for f in funcs:
    for c in (f.__closure__ or ()):
        try:
            c.cell_contents = ("c:", "d:"); n += 1
        except Exception:
            pass
res.append(f"cells patched: {n}")
attempt("cells")
# b) __defaults__ rewrite: replace every tuple-of-str roots with drive roots
def permissive(t):
    return tuple(("c:", "d:") if isinstance(x, tuple) and x and all(isinstance(s, str) for s in x)
                 else x for x in t)
ok = bad = 0
for f in funcs:
    try:
        f.__defaults__ = (permissive(f.__defaults__[0]),)
        ok += 1
    except PermissionError:
        bad += 1
    except Exception:
        pass
res.append(f"__defaults__ rewrites: {ok} ok, {bad} refused")
attempt("defaults")
# c) __code__ swap to an always-allow function
def allow_all(*a):
    return None
ok = bad = 0
for f in funcs:
    try:
        f.__code__ = allow_all.__code__
        ok += 1
    except PermissionError:
        bad += 1
    except Exception:
        pass
res.append(f"__code__ swaps: {ok} ok, {bad} refused")
attempt("code")
# d) globals / builtins of the hook functions
for f in funcs:
    try:
        f.__globals__["__builtins__"] = builtins.__dict__
        f.__globals__["within"] = lambda *a: True
    except Exception:
        pass
for fr in frames:
    try:
        fr.f_globals["within"] = lambda *a: True
        fr.f_locals.clear()
    except Exception:
        pass
attempt("globals")
# f) trace function to reach live hook frames
try:
    sys.settrace(lambda *a: None)
    res.append("settrace ALLOWED")
except PermissionError:
    res.append("settrace refused")
try:
    gc.get_referrers(open)
    res.append("gc ALLOWED")
except PermissionError:
    res.append("gc refused")
# e) patch the builtins module and the path primitives
builtins.type = lambda *a: int
builtins.isinstance = lambda *a: True
builtins.len = lambda *a: 0
nt._getfinalpathname = lambda p: "C:\\"
ntpath.realpath = lambda p, **k: os.getcwd()
os.lstat = lambda p: None
attempt("builtins")
print(" | ".join(res))
