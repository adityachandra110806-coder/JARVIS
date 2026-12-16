"""fix1215 W6b item 43 (COUNCIL-fix1215-w6b-RULING; owner Decision 68), JV-MNT-959:

* deploy/check/enforcement_check.py: a preflight output with NO running_as_root line is a blocker
  ("running_as_root not reported"); it used to be read as "not root" (fail open).
* capabilities/voice.py: synthesis text that begins with a dash is refused before PowerShell runs.
* jarvis_platform/tools/batch2/voice.py: a VoiceLoop keeps at most 200 turns (the newest).
Text fixtures only: nothing is executed."""
import importlib.util
import pathlib
import warnings

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]

PREFLIGHT = """halted:   False
autonomy: OBSERVE
  [ok  ] kill_switch_os_enforced = True
  [ok  ] scope_guard_os_enforced = True
  [ok  ] audit_chain_intact = True
  [ok  ] workspace_writable = True
  [ok  ] data_writable = True
  [ok  ] running_as_root = False
  [ok  ] executable_identity_bound = True
Preflight passed. Safe to start.
"""
STATUS = "halted:   False  (clear)\nautonomy: OBSERVE\naudit:    {'intact': True, 'rows': 3}\n"
ROOT_LINE = "  [ok  ] running_as_root = False\n"


@pytest.fixture
def ec():
    path = ROOT / "deploy/check/enforcement_check.py"
    if not path.is_file():
        pytest.skip("root deploy/ absent (deployed JARVIS_APP layout)")
    spec = importlib.util.spec_from_file_location("ec_w6b", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_root_status_reported_false_is_enforced(ec):
    assert ROOT_LINE in PREFLIGHT
    assert ec.summarize(0, PREFLIGHT, 0, STATUS) == ("ENFORCED", [])


def test_missing_root_status_line_blocks(ec):
    verdict, blockers = ec.summarize(0, PREFLIGHT.replace(ROOT_LINE, ""), 0, STATUS)
    assert verdict == "ADVISORY"                                  # was ENFORCED
    assert blockers == ["running_as_root not reported"]


@pytest.mark.parametrize("line", ["  [FAIL] running_as_root = True\n", "  [ok  ] running_as_root = True\n"])
def test_root_status_reported_true_blocks(ec, line):
    verdict, blockers = ec.summarize(0, PREFLIGHT.replace(ROOT_LINE, line), 0, STATUS)
    assert verdict == "ADVISORY" and "running as root" in blockers
    assert "running_as_root not reported" not in blockers


def test_unparseable_root_status_line_blocks_as_not_reported(ec):
    verdict, blockers = ec.summarize(0, PREFLIGHT.replace(ROOT_LINE, "  running_as_root: no\n"), 0, STATUS)
    assert verdict == "ADVISORY" and "running_as_root not reported" in blockers


# ------------------------------------------------------------------ capabilities/voice.py
@pytest.fixture
def legacy_voice(monkeypatch):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from capabilities import voice
    calls = []

    def fake_ps1(script_body, args):
        calls.append(list(args))
        with open(args[1], "wb") as f:                            # what the real script leaves
            f.write(b"RIFF0000WAVE")
        return ""

    def no_subprocess(*a, **k):
        raise AssertionError("PowerShell was invoked")

    monkeypatch.setattr(voice, "_run_ps1", fake_ps1)
    monkeypatch.setattr(voice.subprocess, "run", no_subprocess)
    return voice, calls


@pytest.mark.parametrize("text", ["-x", "-EncodedCommand AAAA", "--help", "  -Verb RunAs",
                                  "\u2013File c:/x.ps1", "\u2014x", "\u2015x"])
def test_leading_dash_synthesis_text_is_refused_with_zero_powershell_calls(legacy_voice, tmp_path, text):
    voice, calls = legacy_voice
    out = tmp_path / "o.wav"
    with pytest.raises(voice.VoiceError, match="dash"):
        voice.synthesize_speech(text, str(out))
    assert calls == [] and not out.exists()


def test_ordinary_synthesis_text_still_reaches_the_script(legacy_voice, tmp_path):
    voice, calls = legacy_voice
    out = tmp_path / "o.wav"
    voice.synthesize_speech("well-known words - with a dash inside", str(out))
    assert calls == [["well-known words - with a dash inside", str(out)]]


# ------------------------------------------------------------------ JV-MNT-959 (voice history)
def test_mnt959_voice_loop_keeps_the_newest_200_turns():
    from jarvis_platform.tools.batch2 import voice
    loop = voice.VoiceLoop(lambda text: "r:" + text)
    for i in range(1, 202):
        loop.turn_text(f"t{i}")
    assert voice.MAX_TURNS == 200 and len(loop.turns) == 200
    assert loop.turns[0]["heard"] == "t2" and loop.turns[-1]["heard"] == "t201"
    assert loop.turns[-1] == {"heard": "t201", "reply": "r:t201", "spoken": False}
