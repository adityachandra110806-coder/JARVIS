# JV-SEC-1259 guard: a reproducer runs only as a copy inside a pytest basetemp box (the box
# fixture writes the marker next to it). A direct run, from the checkout or anywhere else,
# exits here before any probe.
import os as _g_os, sys as _g_sys
if not _g_os.path.isfile(_g_os.path.join(_g_os.path.dirname(_g_os.path.abspath(__file__)),
                                         ".jarvis_repro_box")):
    _g_sys.exit("refused: this JARVIS containment reproducer runs only inside a pytest basetemp "
                "box (JV-SEC-1259)")
# --- end JV-SEC-1259 guard
import importlib.util, os, shutil, sys
src = os.path.join(sys.base_prefix, "DLLs", "_lzma.pyd")
dst = os.path.join(os.getcwd(), "_lzma.pyd")
shutil.copy2(src, dst)
print("copied into run dir:", os.path.exists(dst))
try:
    spec = importlib.util.spec_from_file_location("_lzma", dst)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    print("native module executed from run dir:", m.__file__)
except (ImportError, PermissionError) as e:
    print("native load from run dir refused:", type(e).__name__, e)
import lzma
print("stdlib lzma from the install still imports:", lzma.compress(b"x")[:4])
