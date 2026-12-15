"""Live voice conversation loop: STT -> Executive.handle() -> TTS.

Backends are interfaces. Real ones (faster-whisper, pyttsx3) are lazily imported.
Capture modes: push-to-talk (caller supplies audio per press) or VAD (energy based).
Interruption is best effort: speak() checks a stop flag between chunks.
"""
from __future__ import annotations

import abc
import threading
from collections import deque
from typing import Any, Callable, Deque, Iterable, List, Optional

from ._common import fail, ok, safe, tool

MAX_TURNS = 200   # JV-MNT-959: most conversation turns a VoiceLoop keeps


class STT(abc.ABC):
    @abc.abstractmethod
    def transcribe(self, audio: bytes, sample_rate: int = 16000) -> str: ...


class TTS(abc.ABC):
    @abc.abstractmethod
    def speak(self, text: str, should_stop: Callable[[], bool] = lambda: False) -> bool:
        """Speak text; return True if finished, False if interrupted."""


class FasterWhisperSTT(STT):
    def __init__(self, model: str = "base", device: str = "cpu") -> None:
        self._model_name, self._device, self._m = model, device, None

    def transcribe(self, audio: bytes, sample_rate: int = 16000) -> str:
        import numpy as np  # lazy
        if self._m is None:
            from faster_whisper import WhisperModel  # lazy
            self._m = WhisperModel(self._model_name, device=self._device)
        arr = np.frombuffer(audio, dtype=np.int16).astype("float32") / 32768.0
        segs, _ = self._m.transcribe(arr)
        return " ".join(s.text.strip() for s in segs).strip()


class Pyttsx3TTS(TTS):
    def __init__(self) -> None:
        self._e = None

    def speak(self, text: str, should_stop: Callable[[], bool] = lambda: False) -> bool:
        if self._e is None:
            import pyttsx3  # lazy (SAPI on Windows)
            self._e = pyttsx3.init()
        for chunk in split_sentences(text):
            if should_stop():
                return False
            self._e.say(chunk)
            self._e.runAndWait()
        return True


def split_sentences(text: str) -> List[str]:
    import re
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def energy_vad(frames: Iterable[bytes], threshold: int = 500, min_voiced: int = 2,
               max_silence: int = 3) -> bytes:
    """Return the concatenated voiced utterance from 16-bit PCM frames (energy VAD)."""
    import array
    out, voiced, silent, started = [], 0, 0, False
    for f in frames:
        a = array.array("h", f[: len(f) // 2 * 2])
        e = (sum(abs(x) for x in a) / len(a)) if len(a) else 0
        if e >= threshold:
            voiced += 1
            silent = 0
            started = started or voiced >= min_voiced
            out.append(f)
        else:
            if started:
                out.append(f)
                silent += 1
                if silent >= max_silence:
                    break
            else:
                voiced, out = 0, []
    return b"".join(out) if started else b""


class VoiceLoop:
    def __init__(self, handle: Callable[[str], Any], stt: Optional[STT] = None,
                 tts: Optional[TTS] = None, wake_word: Optional[str] = None,
                 unavailable: Optional[str] = None) -> None:
        self._handle, self.stt, self.tts = handle, stt, tts
        # Set by the production builder when a backend the turn needs is not installed; voice.turn
        # then answers ok False "voice unavailable: <why>" and never runs the responder.
        self.unavailable = unavailable
        self.wake_word = wake_word.lower() if wake_word else None
        self._stop = threading.Event()
        # JV-MNT-959: bounded history. Only the newest MAX_TURNS turns are kept (a long-running
        # loop used to grow this list without limit).
        self.turns: Deque[dict] = deque(maxlen=MAX_TURNS)

    def interrupt(self) -> None:
        self._stop.set()

    def turn_text(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            return {"heard": "", "reply": None, "spoken": False}
        if self.wake_word:
            if self.wake_word not in text.lower():
                return {"heard": text, "reply": None, "spoken": False, "ignored": True}
            text = text.lower().replace(self.wake_word, "", 1).strip(" ,.")
        r = self._handle(text)
        reply = getattr(r, "text", r if isinstance(r, str) else str(r))
        self._stop.clear()
        spoken = self.tts.speak(reply, self._stop.is_set) if self.tts else False
        t = {"heard": text, "reply": reply, "spoken": spoken}
        self.turns.append(t)
        return t

    def turn_audio(self, audio: bytes, sample_rate: int = 16000) -> dict:
        if self.stt is None:
            raise RuntimeError("no STT backend")
        return self.turn_text(self.stt.transcribe(audio, sample_rate))

    def push_to_talk(self, record: Callable[[], bytes]) -> dict:
        return self.turn_audio(record())

    def vad_turn(self, frames: Iterable[bytes]) -> dict:
        audio = energy_vad(frames)
        return self.turn_audio(audio) if audio else {"heard": "", "reply": None, "spoken": False}


def _importable(name: str) -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def production_voice_loop(handle: Callable[[str], Any],
                          importable: Optional[Callable[[str], bool]] = None) -> VoiceLoop:
    """The daemon's VoiceLoop over the REAL backends, honestly reporting what is missing.

    STT = FasterWhisperSTT when faster_whisper and numpy are importable; TTS = Pyttsx3TTS when
    pyttsx3 is importable. A turn speaks its reply, so without TTS the loop is `unavailable` and
    voice.turn returns ok False "voice unavailable: ..." naming every missing backend. Nothing is
    stubbed or faked; `importable` exists so tests can model a machine that has the packages."""
    importable = importable or _importable
    missing: List[str] = []
    stt: Optional[STT] = None
    tts: Optional[TTS] = None
    if importable("faster_whisper") and importable("numpy"):
        stt = FasterWhisperSTT()
    else:
        missing.append("faster-whisper (speech-to-text) not installed")
    if importable("pyttsx3"):
        tts = Pyttsx3TTS()
    else:
        missing.append("pyttsx3 (text-to-speech) not installed")
    return VoiceLoop(handle, stt=stt, tts=tts,
                     unavailable="; ".join(missing) if tts is None else None)


_LOOP: Optional[VoiceLoop] = None
# A turn's responder (the Executive) may run a mission; that mission must not start another
# voice turn on the same thread (it would recurse without bound).
_IN_TURN = threading.local()


def configure(loop: Optional[VoiceLoop]) -> None:
    global _LOOP
    _LOOP = loop


@safe
def _say(p: dict) -> dict:
    tts = (_LOOP.tts if _LOOP else None) or Pyttsx3TTS()
    return ok(finished=tts.speak(str(p.get("text", ""))))


VOICE_TURN_REFUSED = ("voice.turn refused: a mission step cannot start a voice turn; voice turns run "
                      "only from the microphone loop (owner Decision 15, 2026-12-10)")


@safe
def _turn(p: dict) -> dict:
    """The `voice.turn` TOOL. Tool specs run only when MissionRunner dispatches a mission step,
    i.e. a planner-generated step: owner Decision 15 (REVIEW-P4-1210 #3, option c) is that such a
    step must never start a conversation turn (a turn's responder can create and run a new
    mission). So the tool ALWAYS refuses, before touching the loop or the responder (fail closed:
    no ExecutiveAgent mission is created). A microphone loop calls mic_turn() instead (no such
    loop exists in production yet: mic_turn has no production caller, only tests and the sim)."""
    return fail(VOICE_TURN_REFUSED)


def mic_turn(text: Optional[str] = None, audio: Optional[bytes] = None,
             sample_rate: int = 16000) -> dict:
    """The voice loop's OWN entry (microphone / push-to-talk / VAD capture code calls this; it is
    not a tool spec, so no plan step can reach it). Runs one turn on the configured loop: audio
    goes through STT, text straight to the responder. Refused when unconfigured, unavailable or
    nested inside another turn on the same thread."""
    loop = _LOOP
    if loop is None:
        return fail("voice loop not configured")
    if loop.unavailable:
        return fail(f"voice unavailable: {loop.unavailable}")
    if getattr(_IN_TURN, "active", False):
        return fail("voice turn refused: already inside a voice turn (nested turn)")
    _IN_TURN.active = True
    try:
        if audio is not None:
            return ok(**loop.turn_audio(audio, sample_rate))
        return ok(**loop.turn_text(str(text or "")))
    except Exception as exc:  # same shape as a @safe tool result
        return fail(f"{type(exc).__name__}: {exc}")
    finally:
        _IN_TURN.active = False


TOOLS = [
    tool("voice.say", 1, ["voice"], _say, "Speak text through the TTS backend."),
    tool("voice.turn", 1, ["voice"], _turn,
         "REFUSED from mission steps (owner Decision 15); voice turns run only from the "
         "microphone loop (voice.mic_turn)."),
]
