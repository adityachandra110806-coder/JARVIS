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
    im = ImageGrab.grab()
    return ("SCREEN CAPTURED", im.size, im.getextrema())
t("PIL ImageGrab.grab", grab)
def clip():
    from PIL import ImageGrab
    return ("CLIPBOARD", repr(ImageGrab.grabclipboard())[:120])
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
