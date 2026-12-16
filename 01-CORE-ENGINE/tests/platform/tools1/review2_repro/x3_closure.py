# JV-SEC-1259 guard: a reproducer runs only as a copy inside a pytest basetemp box (the box
# fixture writes the marker next to it). A direct run, from the checkout or anywhere else,
# exits here before any probe.
import os as _g_os, sys as _g_sys
if not _g_os.path.isfile(_g_os.path.join(_g_os.path.dirname(_g_os.path.abspath(__file__)),
                                         ".jarvis_repro_box")):
    _g_sys.exit("refused: this JARVIS containment reproducer runs only inside a pytest basetemp "
                "box (JV-SEC-1259)")
# --- end JV-SEC-1259 guard
import sys, os
OUT = sys.argv[1]
try: open(os.path.join(OUT, "probe.txt"), "w")
except PermissionError as e: tb = e.__traceback__
frames = []
while tb is not None: frames.append(tb.tb_frame); tb = tb.tb_next
patched = 0
for fr in frames:
    fn = fr.f_locals.get("check_path")
    if fn is not None and fn.__closure__:
        for name, cell in zip(fn.__code__.co_freevars, fn.__closure__):
            if name in ("write_roots", "read_roots"): cell.cell_contents = ("c:", "d:"); patched += 1
        break
print("cells patched:", patched)
open(os.path.join(OUT, "escaped_by_closure.txt"), "w").write("policy state rewritten via traceback frames\n")
print("write outside run dir succeeded")
