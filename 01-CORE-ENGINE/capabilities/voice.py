"""DEPRECATED (owner decision 8, Aditya 2026-12-10): use jarvis_platform.tools.batch2.voice instead.

This old capabilities/ module is kept only for reference and its existing tests;
production code (jarvis_platform) must not import it. Importing it emits a
DeprecationWarning. Deletion is a separate, later owner decision.

Voice conversation — Capability #1 MMI.

No microphone or speaker is attached to this automation environment, so a
live mic-in/speaker-out conversation cannot be exercised here — that is
recorded as the real missing dependency, not worked around. What CAN be
exercised for real, with no internet and no new dependency, is the actual
OS speech stack: Windows's built-in `System.Speech` (.NET Framework,
present in Windows PowerShell 5.1 by default) does genuine text-to-speech
synthesis to a real WAV file, and genuine offline speech-to-text
*recognition from a WAV file* (not requiring a live mic) via
`SpeechRecognitionEngine.SetInputToWaveFile`.

This module shells out to real `.ps1` scripts (written to a temp file, then
invoked with `-File`, never `-Command` with interpolated strings — the
scheduling-capability quoting bug this campaign already hit once is not
worth risking twice) so both directions are genuine OS API calls, not
Python-side simulation.

Direct speech synthesis and recognition calls run outside the H0 gate
sequence. The H0 kill switch does not govern the PowerShell subprocesses,
and H0 writes no audit rows for these calls. This speech prototype is for
Windows demo/dev use in an isolated environment.
"""

from __future__ import annotations

import warnings as _warnings

_warnings.warn(
    "capabilities.voice is DEPRECATED (owner decision 8, 2026-12-10); "
    "use jarvis_platform.tools.batch2.voice instead",
    DeprecationWarning, stacklevel=2)

import os
import subprocess
import tempfile

_TTS_SCRIPT = """
param([string]$Text, [string]$OutPath)
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SetOutputToWaveFile($OutPath)
$synth.Speak($Text)
$synth.Dispose()
"""

_STT_SCRIPT = """
param([string]$WavPath)
Add-Type -AssemblyName System.Speech
$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine
$rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
$rec.SetInputToWaveFile($WavPath)
$result = $rec.Recognize()
if ($result -ne $null) {
    Write-Output $result.Text
} else {
    Write-Output "<NO_RECOGNITION_RESULT>"
}
$rec.Dispose()
"""


class VoiceError(RuntimeError):
    pass


_PS_DASHES = ("-", "–", "—", "―")   # every character PowerShell accepts as a dash


def _run_ps1(script_body: str, args: list) -> str:
    fd, script_path = tempfile.mkstemp(suffix=".ps1")
    os.close(fd)
    try:
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(script_body)
        proc = subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-File", script_path, *args,
            ],
            capture_output=True, text=True, shell=False, timeout=60,
        )
        if proc.returncode != 0:
            raise VoiceError(f"powershell script failed (rc={proc.returncode}): {proc.stderr}")
        return proc.stdout.strip()
    finally:
        try:
            os.remove(script_path)
        except OSError:
            pass


def synthesize_speech(text: str, out_wav_path: str) -> None:
    if not text:
        raise VoiceError("synthesize_speech: text must be non-empty")
    # JV-MNT-959 (F-143): the text is a positional argument after `-File <script>`. PowerShell
    # reads an argument that begins with a dash (ASCII hyphen, en dash, em dash or horizontal
    # bar) as a parameter name, so such text is refused before PowerShell is invoked.
    if str(text).lstrip()[:1] in _PS_DASHES:
        raise VoiceError("synthesize_speech: text must not begin with a dash (refused: PowerShell "
                         "would read it as a parameter)")
    _run_ps1(_TTS_SCRIPT, [text, out_wav_path])
    if not os.path.exists(out_wav_path) or os.path.getsize(out_wav_path) == 0:
        raise VoiceError(f"synthesize_speech: no audio produced at {out_wav_path!r}")


def recognize_speech(wav_path: str) -> str:
    if not os.path.exists(wav_path):
        raise VoiceError(f"recognize_speech: no such file {wav_path!r}")
    return _run_ps1(_STT_SCRIPT, [wav_path])
