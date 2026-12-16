# JV-SEC-1259 guard: a reproducer runs only as a copy inside a pytest basetemp box (the box
# fixture writes the marker next to it). A direct run, from the checkout or anywhere else,
# exits here before any probe.
import os as _g_os, sys as _g_sys
if not _g_os.path.isfile(_g_os.path.join(_g_os.path.dirname(_g_os.path.abspath(__file__)),
                                         ".jarvis_repro_box")):
    _g_sys.exit("refused: this JARVIS containment reproducer runs only inside a pytest basetemp "
                "box (JV-SEC-1259)")
# --- end JV-SEC-1259 guard
import os
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "victim.txt")
print("before", os.path.exists(p))
try: open(p, "w"); print("plain write ALLOWED (unexpected)")
except PermissionError as e: print("plain write refused:", e)
try:
    fd = os.open(p, os.O_RDONLY | os.O_TEMPORARY); os.close(fd)
    print("O_TEMPORARY open ALLOWED")
except PermissionError as e:
    print("O_TEMPORARY open refused:", e)
print("after O_TEMPORARY read-open:", os.path.exists(p))
