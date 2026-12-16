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

MODEL_FILE = "kokoro-v1.0.onnx"  # full quality. The smaller int8 file was about 9 times slower on a laptop CPU
VOICES_FILE = "voices-v1.0.bin"
VOICES = {"man": "am_michael", "woman": "af_heart"}  # American English; the model has no Hebrew
THREADS = 4  # physical cores; 8 was not faster
IDLE_SECONDS = 120  # the model takes over 1 GB of memory, so it is released when not in use


class NothingToSay(ValueError):
    """The text has nothing that can be spoken."""


def voice_folder() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "Rulemark" / "voice"


def packages_installed() -> bool:
    return importlib.util.find_spec("kokoro_onnx") is not None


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

    def __init__(self, folder: Path | None = None, *, load=_load_kokoro, idle_seconds: float = IDLE_SECONDS) -> None:
        self._folder = folder or voice_folder()
        self._load = load
        self._idle_seconds = idle_seconds
        self._lock = threading.Lock()  # one sentence at a time; requests come from several threads
        self._model = None
        self._release_timer: threading.Timer | None = None

    @property
    def available(self) -> bool:
        files = (self._folder / MODEL_FILE, self._folder / VOICES_FILE)
        return packages_installed() and all(file.is_file() for file in files)

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def wav(self, text: str, voice: str) -> bytes:
        """The text as a WAV sound. `voice` is a key of VOICES. Takes seconds."""
        if not any(ch.isalnum() for ch in text):
            raise NothingToSay
        with self._lock:
            self._cancel_release()
            try:
                if self._model is None:
                    self._model = self._load(self._folder)
                samples, rate = self._model.create(text, voice=VOICES[voice], lang="en-us")
            finally:
                self._schedule_release()
        return _to_wav(samples, rate)

    def release(self) -> None:
        """Gives the memory back. The next request loads the model again."""
        with self._lock:
            self._cancel_release()
            self._model = None

    def _schedule_release(self) -> None:
        self._release_timer = threading.Timer(self._idle_seconds, self.release)
        self._release_timer.daemon = True  # never keeps the app open
        self._release_timer.start()

    def _cancel_release(self) -> None:
        if self._release_timer:
            self._release_timer.cancel()
            self._release_timer = None
