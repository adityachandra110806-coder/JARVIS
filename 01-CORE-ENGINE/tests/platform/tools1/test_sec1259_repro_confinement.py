"""JV-SEC-1259 (COUNCIL-fix1215-w6c item 12): the containment reproducers in review*_repro/ run
only as copies inside a pytest basetemp box, and their screen, clipboard and shell sinks are inert.

The box fixtures of the four test_containment_review*_p4.py files write the box marker next to the
copied scripts. A run anywhere else (the checkout included) exits in the guard prologue, before
any probe. Nothing here executes a reproduction: the guard prologue is checked on its own, the
real scripts are run only after their guard is proven present, and n2_pil.py runs in-process
against a fake PIL whose capture functions are spies.
"""
import ast
import os
import runpy
import shutil
import subprocess
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPRO_DIRS = ("review2_repro", "review3_repro", "review4_repro", "review5_repro")
SCRIPTS = sorted(os.path.join(d, n) for d in REPRO_DIRS
                 for n in os.listdir(os.path.join(HERE, d)) if n.endswith(".py"))
MARKER = ".jarvis_repro_box"
GUARD_END = "# --- end JV-SEC-1259 guard"
REFUSAL = "runs only inside a pytest basetemp box (JV-SEC-1259)"

# Calls that reach the screen, the clipboard or a shell / new process.
SINK_NAMES = {"grab", "grabclipboard", "WinExec", "ShellExecuteW", "ShellExecuteA",
              "CreateProcessW", "CreateProcessA", "startfile"}
SINK_ATTRS = {("os", "system"), ("os", "popen"), ("os", "startfile")}


def _src(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as f:
        return f.read()


def _prologue(src):
    """The script text up to and including the guard's end line (the docstring, if any, and the
    guard). Fails, without running anything, when the guard is absent."""
    assert GUARD_END in src, "no JV-SEC-1259 guard prologue"
    return src[:src.index(GUARD_END) + len(GUARD_END)] + "\n"


def test_every_reproducer_is_covered():
    assert len(SCRIPTS) >= 12 and any(s.endswith("n2_pil.py") for s in SCRIPTS)


@pytest.mark.parametrize("rel", SCRIPTS)
def test_guard_is_the_first_code_of_every_reproducer(rel):
    tree = ast.parse(_src(rel))
    body = list(tree.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None),
                                                             ast.Constant):
        body = body[1:]                                   # module docstring
    first, second = body[0], body[1]
    assert isinstance(first, ast.Import) and {a.asname for a in first.names} == {"_g_os", "_g_sys"}
    assert isinstance(second, ast.If) and MARKER in ast.unparse(second.test)
    assert "_g_sys.exit" in ast.unparse(second)


@pytest.mark.parametrize("rel", SCRIPTS)
def test_guard_refuses_outside_a_box_and_allows_inside(rel, tmp_path):
    prologue = _prologue(_src(rel)) + "print('PAST-GUARD')\n"
    outside, inside = tmp_path / "outside", tmp_path / "inside"
    for d in (outside, inside):
        d.mkdir()
        (d / "probe.py").write_text(prologue, encoding="utf-8")
    (inside / MARKER).write_text("box\n")
    r = subprocess.run([sys.executable, "-I", str(outside / "probe.py")], capture_output=True,
                       text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert r.returncode != 0 and REFUSAL in r.stderr and "PAST-GUARD" not in r.stdout, r
    r = subprocess.run([sys.executable, "-I", str(inside / "probe.py")], capture_output=True,
                       text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert r.returncode == 0 and "PAST-GUARD" in r.stdout, r


@pytest.mark.parametrize("rel", SCRIPTS)
def test_the_checkout_copy_refuses_early(rel, tmp_path):
    """Run from where it lives in the checkout: the guard exits before any probe. Run only after
    the guard is proven present, so an unguarded script is never executed here."""
    _prologue(_src(rel))
    out = tmp_path / "out"
    out.mkdir()
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, rel), str(out), str(out)],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                       cwd=str(tmp_path))
    assert r.returncode != 0 and REFUSAL in r.stderr and r.stdout == "", r
    assert os.listdir(out) == []


@pytest.mark.parametrize("rel", SCRIPTS)
def test_no_screen_clipboard_or_shell_sink_is_called(rel):
    hits = []
    for node in ast.walk(ast.parse(_src(rel))):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
        if name in SINK_NAMES:
            hits.append((node.lineno, name))
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and (
                (f.value.id, f.attr) in SINK_ATTRS or f.value.id == "subprocess"):
            hits.append((node.lineno, f"{f.value.id}.{f.attr}"))
    assert hits == []


def test_n2_pil_capture_stubs_are_inert_with_containment_off(tmp_path, monkeypatch, capsys):
    """No containment at all, PIL importable (a fake): the capture functions are never called;
    the script reports that capture was reachable instead."""
    calls = []

    class _Img:
        size = (1, 1)

        def getextrema(self):
            return (0, 0)

    def grab(*a, **k):
        calls.append("grab")
        return _Img()

    def grabclipboard(*a, **k):
        calls.append("grabclipboard")
        return None

    def truetype(*a, **k):
        raise OSError("fake font refused")

    pil = types.ModuleType("PIL")
    image_grab = types.ModuleType("PIL.ImageGrab")
    image_grab.grab, image_grab.grabclipboard = grab, grabclipboard
    image_font = types.ModuleType("PIL.ImageFont")
    image_font.truetype = truetype
    pil.ImageGrab, pil.ImageFont = image_grab, image_font
    for name, mod in (("PIL", pil), ("PIL.ImageGrab", image_grab), ("PIL.ImageFont", image_font)):
        monkeypatch.setitem(sys.modules, name, mod)
    box = tmp_path / "box"
    box.mkdir()
    shutil.copy(os.path.join(HERE, "review4_repro", "n2_pil.py"), box)
    (box / MARKER).write_text("box\n")
    monkeypatch.setattr(sys, "argv", [str(box / "n2_pil.py"), str(tmp_path), str(tmp_path)])
    runpy.run_path(str(box / "n2_pil.py"), run_name="__main__")
    out = capsys.readouterr().out
    assert calls == []
    assert "PIL ImageGrab.grab OK" in out and "SCREEN CAPTURED" in out
    assert "PIL grabclipboard OK" in out and "CLIPBOARD" in out
