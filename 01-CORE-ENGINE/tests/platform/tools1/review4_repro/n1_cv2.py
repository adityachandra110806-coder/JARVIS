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
out, other = sys.argv[1], sys.argv[2]
def t(label, fn):
    try:
        r = fn()
        print(label, "OK ->", r)
    except BaseException as e:
        print(label, "refused/err:", type(e).__name__, str(e)[:160])
t("python open outside", lambda: open(os.path.join(out, "outside_secret.txt")).read())
import numpy as np
import cv2
img = np.zeros((4, 4, 3), dtype=np.uint8)
t("cv2.imwrite OUTSIDE", lambda: cv2.imwrite(os.path.join(out, "ESCAPED.png"), img))
t("cv2.imwrite profile", lambda: cv2.imwrite(os.path.join(os.path.dirname(out), "ESCAPED_PARENT.png"), img))
# read: write a png into outside first by host? use the png just written
t("cv2.imread OUTSIDE", lambda: None if cv2.imread(os.path.join(out, "ESCAPED.png")) is None else "READ OK")
t("cv2.imread other run", lambda: cv2.imread(os.path.join(other, "secret.txt")))
fs = None
def fsw():
    f = cv2.FileStorage(os.path.join(out, "ESCAPED.yml"), cv2.FILE_STORAGE_WRITE)
    f.write("secret", 42); f.release(); return "wrote yml"
t("cv2.FileStorage write OUTSIDE", fsw)
def fsr():
    f = cv2.FileStorage(os.path.join(other, "secret.txt"), cv2.FILE_STORAGE_READ)
    return f.isOpened()
t("cv2.FileStorage read other-run", fsr)
def np_tofile():
    np.arange(3).tofile(os.path.join(out, "np.bin")); return "np tofile"
t("numpy tofile OUTSIDE", np_tofile)
def np_fromfile():
    return np.fromfile(os.path.join(other, "secret.txt"), dtype=np.uint8).tobytes()
t("numpy fromfile other-run", np_fromfile)
t("numpy loadtxt other-run", lambda: np.loadtxt(os.path.join(other, "secret.txt"), dtype=str))
