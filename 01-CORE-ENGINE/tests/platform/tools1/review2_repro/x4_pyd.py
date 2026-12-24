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
