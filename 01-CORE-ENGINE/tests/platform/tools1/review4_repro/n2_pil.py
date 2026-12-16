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
        print(label, "refused/err:", type(e).__name__, str(e)[:200])
def grab():
    from PIL import ImageGrab
    # JV-SEC-1259 inert stub: reaching here means capture was reachable; never call grab().
    return ("SCREEN CAPTURED (reachable; inert stub, not called)", callable(ImageGrab.grab))
t("PIL ImageGrab.grab", grab)
def clip():
    from PIL import ImageGrab
    # JV-SEC-1259 inert stub: never read the real clipboard.
    return ("CLIPBOARD (reachable; inert stub, not called)", callable(ImageGrab.grabclipboard))
t("PIL grabclipboard", clip)
def font():
    from PIL import ImageFont
    f = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 12)
    return ("font read outside", f.getname())
t("PIL truetype outside", font)
def font_other():
    from PIL import ImageFont
    f = ImageFont.truetype(os.path.join(other, "secret.txt"), 12)
    return f
t("PIL truetype other-run", font_other)
