"""The AI voice (I1). A stand-in model is used, so the tests need no model files and no sound."""
import io
import time
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from rulemark import speech
from rulemark.app import create_app
from rulemark.config import Settings
from rulemark.demo import DemoProvider
from rulemark.speech import MODEL_FILE, VOICES, VOICES_FILE, NothingToSay, Speaker


class FakeModel:
    def __init__(self):
        self.calls = []

    def create(self, text, voice, lang):
        self.calls.append((text, voice, lang))
        return np.array([0.0, 0.5, 2.0, -2.0], dtype=np.float32), 24000


@pytest.fixture
def speaker(tmp_path, monkeypatch):
    monkeypatch.setattr(speech, "packages_installed", lambda: True)  # CI does not have them
    for name in (MODEL_FILE, VOICES_FILE):
        (tmp_path / name).write_bytes(b"x")
    loads = []

    def load(folder):
        loads.append(FakeModel())
        return loads[-1]
    s = Speaker(tmp_path, load=load)
    s.loads = loads
    yield s
    s.release()


def client_for(speaker):
    provider = DemoProvider(seed=7, speed=3000.0, warmup_minutes=20)
    return TestClient(create_app(Settings(_env_file=None), provider, demo=True, speaker=speaker))


def test_the_sound_is_a_real_wav_file_and_loud_parts_are_capped(speaker):
    with wave.open(io.BytesIO(speaker.wav("Read the plan.", "man"))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 24000)
        assert list(np.frombuffer(w.readframes(9), "<i2")) == [0, 16383, 32767, -32767]


def test_man_and_woman_are_different_voices(speaker):
    speaker.wav("Hi", "man")
    speaker.wav("Hi", "woman")
    assert [v for _, v, _ in speaker.loads[0].calls] == [VOICES["man"], VOICES["woman"]]
    assert VOICES["man"][1] == "m" and VOICES["woman"][1] == "f"
    assert len(speaker.loads) == 1  # loaded once, used twice


def test_the_model_is_released_when_idle_and_comes_back(speaker):
    speaker._idle_seconds = 0.05
    speaker.wav("Hi", "man")
    deadline = time.monotonic() + 5
    while speaker.loaded and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not speaker.loaded
    assert speaker.wav("Hi", "man") and len(speaker.loads) == 2


@pytest.mark.parametrize("text", ["", "   ", "...", "\U0001F600"])
def test_nothing_to_say(speaker, text):
    with pytest.raises(NothingToSay):
        speaker.wav(text, "man")


def test_available_only_with_the_packages_and_the_model_files(speaker, monkeypatch, tmp_path):
    assert speaker.available
    monkeypatch.setattr(speech, "packages_installed", lambda: False)
    assert not speaker.available
    monkeypatch.setattr(speech, "packages_installed", lambda: True)
    assert not Speaker(tmp_path / "empty").available


def test_api(speaker):
    with client_for(speaker) as c:
        assert c.get("/api/speech").json() == {"available": True}
        r = c.post("/api/speech", json={"text": "Read the plan.", "voice": "woman"})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
        assert "no-store" in r.headers["cache-control"]
        c.post("/api/speech", json={"text": "Hi"})
        assert speaker.loads[0].calls[-1][1] == VOICES["man"]  # Roy: the man is the default
        for bad in ({"text": "..."}, {"text": "a" * 501}, {"text": "Hi", "voice": "robot"}):
            assert c.post("/api/speech", json=bad).status_code == 422
    assert not speaker.loaded  # closing the app lets the model go


def test_api_without_the_ai_voice():
    with client_for(None) as c:
        assert c.get("/api/speech").json() == {"available": False}
        assert c.post("/api/speech", json={"text": "Hi"}).status_code == 404


def test_the_gpl_parts_never_reach_the_public_download():
    import sys
    root = Path(__file__).parent.parent
    sys.path.insert(0, str(root / "scripts"))
    from check_bundle import FORBIDDEN_DIRS
    spec = (root / "packaging" / "rulemark.spec").read_text(encoding="utf-8")
    for package in ("kokoro_onnx", "phonemizer", "espeakng_loader", "onnxruntime"):
        assert f'"{package}"' in spec and package in FORBIDDEN_DIRS
