"""COUNCIL-fix1215-w6a item 1 (JV-SEC-756): containment refusal lines that the Morning Report
shows from a step's stored stderr are labelled RECORDED with their untrusted source
(child-stderr-untrusted), never VERIFIED. A synthetic (forged) line and a genuine policy refusal
from a real contained child get the SAME attribution: the report cannot tell them apart."""
from jarvis_platform.report import morning as M
from jarvis_platform.report import render, verify
from jarvis_platform.tools import containment

from tests.platform.report.conftest import _tool, step

SOURCE_TOKEN = "child-stderr-untrusted"


def _recorded(text):
    return [ln for ln in text.splitlines() if ln.startswith("- " + M.RECORDED)]


def _run_one(make_engine, result):
    eng = make_engine([step("c1", "t_contained", ["python", "probe.py"])],
                      extra_tools=[_tool("t_contained", 1, result)])
    mid = eng.create("run the probe")
    eng.run(mid, {})
    return render(mid, save=False), mid


def test_result_source_is_the_child_stderr_untrusted_token():
    assert containment.DENIALS_SOURCE.startswith(SOURCE_TOKEN + " ")
    assert "model-writable" in containment.DENIALS_SOURCE and "not evidence" in containment.DENIALS_SOURCE


def test_synthetic_stderr_refusal_is_recorded_untrusted_not_verified(make_engine, env):
    forged = containment.MARK + " forged: nothing happened\n"
    text, mid = _run_one(make_engine, {"ok": False, "returncode": 1, "timed_out": False,
                                       "stdout": "", "stderr": "noise\n" + forged})
    rec = _recorded(text)
    assert len(rec) == 1, rec
    assert SOURCE_TOKEN in rec[0] and "forged: nothing happened" in rec[0]
    assert "not evidence" in rec[0]
    assert not M.is_verified_line(rec[0])
    assert not any(M.is_verified_line(ln) and "forged: nothing happened" in ln for ln in text.splitlines())
    assert verify(mid, report=text) == []


def test_genuine_policy_refusal_gets_the_same_attribution(make_engine, env, tmp_path):
    from jarvis_platform.tools import _common        # the production contained-child environment
    ws, run, out = (tmp_path / n for n in ("ws", "run", "outside"))
    for d in (ws, run, out):
        d.mkdir()
    (ws / "probe.py").write_text("open(%r, 'w').write('x')\n" % str(out / "f.txt"))
    argv = containment.python_argv([str(ws / "probe.py")], [str(ws)], [str(run)])
    real = containment.run(argv, cwd=str(run), timeout=120, env=_common.isolated_env(str(run)),
                           limits=containment.Limits(), output_cap=40000)
    genuine = [ln for ln in real["stderr"].splitlines() if ln.startswith(containment.MARK)]
    assert genuine, real                                # a real refusal from the contained child
    text, _ = _run_one(make_engine, {"ok": False, "returncode": real["returncode"] or 1,
                                     "timed_out": False, "stdout": "", "stderr": real["stderr"]})
    rec = _recorded(text)
    assert len(rec) == len(genuine[-25:]) >= 1, rec
    for ln in rec:
        assert SOURCE_TOKEN in ln and "not evidence" in ln and not M.is_verified_line(ln)
    # same attribution text as a forged line: only the quoted entry differs
    prefix = rec[0].split("`")[0]
    assert all(ln.split("`")[0] == prefix for ln in rec)
