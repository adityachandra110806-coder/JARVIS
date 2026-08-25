import os
import tempfile

import pytest

from capabilities.voice import synthesize_speech, recognize_speech, VoiceError


@pytest.mark.live  # shells out to a real OS speech engine via powershell.exe
def test_real_tts_then_stt_roundtrip():
    wav = os.path.join(tempfile.gettempdir(), "jarvis_voice_pytest.wav")
    if os.path.exists(wav):
        os.remove(wav)
    synthesize_speech("Jarvis capability one voice test", wav)
    assert os.path.getsize(wav) > 0
    text = recognize_speech(wav)
    assert "voice test" in text.lower() or "jarvis" in text.lower()
    os.remove(wav)


def test_empty_text_rejected():
    with pytest.raises(VoiceError):
        synthesize_speech("", "unused.wav")


def test_recognize_missing_file_rejected():
    with pytest.raises(VoiceError):
        recognize_speech("C:\\does\\not\\exist.wav")
