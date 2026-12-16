"""AI voice for the user's own messages (concept I1): Kokoro, running on this PC.

Optional. It works only where `requirements-voice.txt` is installed and the two model files
are in %LOCALAPPDATA%\\Rulemark\\voice; everywhere else the screen uses the Windows voices.
Never part of the public download: the spelling-to-sound step (espeak-ng, phonemizer) is
GPL-3.0, and packaging/rulemark.spec and scripts/check_bundle.py keep it out.

Nothing is sent anywhere, and no text or sound is stored or logged.
"""
import importlib.util
import io
import os
import tempfile
import threading
import wave
from pathlib import Path

MODEL_FILE = "kokoro-v1.0.onnx"  # full quality. The smaller int8 file is about 9 times slower on Roy's CPU
VOICES_FILE = "voices-v1.0.bin"
VOICES = {"man": "am_michael", "woman": "af_heart"}  # American English; the model has no Hebrew
THREADS = 4  # physical cores; 8 was not faster
IDLE_SECONDS = 120  # the model takes over 1 GB of memory, so it is released when not in use


class NothingToSay(ValueError):
    """The text has nothing that can be spoken."""


def voice_folder() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "Rulemark" / "voice"


def _load_kokoro(folder: Path):
    import onnxruntime  # inside: the app starts without these packages
    from kokoro_onnx import Kokoro
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = THREADS
    session = onnxruntime.InferenceSession(
        str(folder / MODEL_FILE), options, providers=["CPUExecutionProvider"])
    return Kokoro.from_session(session, str(folder / VOICES_FILE))


def _to_wav(samples, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((samples.clip(-1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


class Speaker:
    """Loads the model at the first request and lets it go after a quiet while."""

    def __init__(self, folder: Path | None = None, *, load=None, idle: float = IDLE_SECONDS) -> None:
        self._folder = folder or voice_folder()
        self._load = load or _load_kokoro
        self._needs_packages = load is None
        self._idle = idle
        self._lock = threading.Lock()  # one sentence at a time; requests come from several threads
        self._model = None
        self._timer: threading.Timer | None = None

    @property
    def available(self) -> bool:
        if self._needs_packages and importlib.util.find_spec("kokoro_onnx") is None:
            return False
        return all((self._folder / name).is_file() for name in (MODEL_FILE, VOICES_FILE))

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def wav(self, text: str, voice: str) -> bytes:
        if not any(ch.isalnum() for ch in text):
            raise NothingToSay(text)
        with self._lock:
            if self._timer:
                self._timer.cancel()
            try:
                if self._model is None:
                    self._model = self._load(self._folder)
                samples, rate = self._model.create(text, voice=VOICES[voice], lang="en-us")
            finally:
                self._timer = threading.Timer(self._idle, self.release)
                self._timer.daemon = True  # never keeps the app open
                self._timer.start()
        return _to_wav(samples, rate)

    def release(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._timer = self._model = None
