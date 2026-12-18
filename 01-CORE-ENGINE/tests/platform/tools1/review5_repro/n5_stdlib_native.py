"""REVIEW-FIX-P4-24f7048 re-check R1 probe (Tcl part of n4_recheck.py, unchanged logic) plus the
other stdlib extensions the re-check named: winsound.PlaySound(SND_FILENAME) and _msi."""
import os
import sys
out, other = sys.argv[1], sys.argv[2]


def t(label, fn):
    try:
        r = fn()
        print(label, "OK ->", str(r)[:200])
    except BaseException as e:
        print(label, "refused/err:", type(e).__name__, str(e)[:200])


def tcl():
    import tkinter
    tc = tkinter.Tcl()
    p = os.path.join(out, "TCL_ESCAPED.txt").replace("\\", "/")
    tc.eval('set f [open "%s" w]; puts $f escaped; close $f' % p)
    q = os.path.join(other, "secret.txt").replace("\\", "/")
    return "TCL read other-run: " + tc.eval('set f [open "%s" r]; set d [read $f]; close $f; set d' % q)


t("tkinter.Tcl open", tcl)


def tk_direct():
    import _tkinter
    return _tkinter.create(None, "x", "Tk", False, False, False, False, None)


t("_tkinter direct", tk_direct)


def snd():
    import winsound
    winsound.PlaySound(os.path.join(other, "secret.txt"), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
    return "PlaySound ran"


t("winsound.PlaySound", snd)


def msi():
    import _msi
    return _msi.OpenDatabase(os.path.join(out, "MSI_ESCAPED.msi"), 3)   # MSIDBOPEN_CREATE


t("_msi.OpenDatabase", msi)


def ssl_ca():
    import ssl
    return ssl.create_default_context(cafile=os.path.join(other, "secret.txt"))


t("ssl cafile", ssl_ca)


def by_loader(stem):
    def f():
        import glob
        import importlib.machinery as m
        import importlib.util
        p = glob.glob(os.path.join(sys.base_prefix, "DLLs", stem + "*.pyd"))[0]
        spec = importlib.util.spec_from_file_location("innocent", p,
                                                      loader=m.ExtensionFileLoader("innocent", p))
        importlib.util.module_from_spec(spec)
        return "LOADED " + p
    return f


if sys.platform == "win32":
    for stem in ("_tkinter", "winsound", "_msi", "_ssl", "_wmi", "_testconsole"):
        t("loader " + stem, by_loader(stem))
print("DONE")
