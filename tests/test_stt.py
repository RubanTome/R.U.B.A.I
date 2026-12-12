import shutil
import subprocess
from types import SimpleNamespace

import pytest

from rubai.stt import MAX_AUDIO_BYTES, Transcriber, TranscriptionError


class FakeModel:
    def __init__(self, size, **kwargs):
        self.size = size
        self.kwargs = kwargs
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        segments = [
            SimpleNamespace(text=" Quelle heure"),
            SimpleNamespace(text=" est-il ? "),
        ]
        return iter(segments), SimpleNamespace(language="fr")


def make(**kwargs):
    created = []

    def factory(size, **kw):
        created.append(FakeModel(size, **kw))
        return created[-1]

    t = Transcriber(
        model_size="tiny",
        language="fr-FR",
        model_factory=factory,
        decoder=lambda f, sampling_rate: [0.0] * 16000,
        **kwargs,
    )
    return t, created


def test_transcribe_joins_segments_and_uses_the_language():
    t, created = make()
    assert not t.ready
    assert t.transcribe(b"audio") == "Quelle heure est-il ?"
    assert t.ready
    assert created[0].size == "tiny"
    assert created[0].calls[0]["language"] == "fr"
    assert created[0].calls[0]["vad_filter"] is True
    assert created[0].calls[0]["without_timestamps"] is True
    assert created[0].calls[0]["condition_on_previous_text"] is False
    assert "R.U.B.A.I" in created[0].calls[0]["initial_prompt"]


def test_model_is_loaded_once():
    t, created = make()
    t.transcribe(b"a")
    t.transcribe(b"b")
    assert len(created) == 1


def test_empty_and_too_long_audio():
    t, _ = make()
    with pytest.raises(TranscriptionError):
        t.transcribe(b"")
    with pytest.raises(TranscriptionError, match="too long"):
        t.transcribe(b"x" * (MAX_AUDIO_BYTES + 1))


def test_model_load_failure_is_readable():
    def broken(size, **kw):
        raise RuntimeError("no network")

    t = Transcriber(
        model_size="tiny", model_factory=broken, decoder=lambda f, sampling_rate: []
    )
    with pytest.raises(TranscriptionError, match="Whisper model 'tiny'"):
        t.transcribe(b"audio")


@pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="needs ffmpeg to create a test file"
)
def test_real_decoder_reads_browser_webm(tmp_path):
    """The real decoder must read what MediaRecorder produces (webm/opus)."""
    pytest.importorskip("faster_whisper")
    path = tmp_path / "rec.webm"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "libopus",
            str(path),
        ],
        check=True,
    )
    t = Transcriber(model_size="tiny", model_factory=FakeModel)
    samples = t._decode(path.read_bytes())
    assert 15000 < len(samples) < 17000  # about 1 second at 16 kHz


def test_default_model_depends_on_the_gpu(monkeypatch):
    import ctranslate2

    from rubai import stt

    monkeypatch.setattr(ctranslate2, "get_cuda_device_count", lambda: 1)
    assert stt.default_model_size() == "turbo"
    monkeypatch.setattr(ctranslate2, "get_cuda_device_count", lambda: 0)
    assert stt.default_model_size() == "small"


def test_segments_that_are_not_speech_are_dropped():
    class NoisyModel(FakeModel):
        def transcribe(self, audio, **kwargs):
            segments = [
                SimpleNamespace(text=" Bonjour", no_speech_prob=0.1),
                SimpleNamespace(
                    text=" Sous-titres par la communauté", no_speech_prob=0.9
                ),
            ]
            return iter(segments), None

    t = Transcriber(
        model_size="tiny",
        model_factory=NoisyModel,
        decoder=lambda f, sampling_rate: [0.0],
    )
    assert t.transcribe(b"audio") == "Bonjour"


def test_cpu_options(monkeypatch):
    from rubai import stt

    monkeypatch.setattr(stt, "has_cuda_gpu", lambda: False)
    t, created = make()
    t.transcribe(b"a")
    assert created[0].kwargs["device"] == "cpu"
    assert created[0].kwargs["compute_type"] == "int8"


def test_beam_size_is_fast_on_cpu_and_precise_on_gpu(monkeypatch):
    from rubai import stt

    monkeypatch.setattr(stt, "has_cuda_gpu", lambda: False)
    t, created = make()
    t.transcribe(b"a")
    assert created[0].calls[0]["beam_size"] == 1

    monkeypatch.setattr(stt, "has_cuda_gpu", lambda: True)
    t, created = make()
    t.transcribe(b"a")
    assert created[0].calls[0]["beam_size"] == 5


def test_beam_size_can_be_chosen(monkeypatch):
    from rubai import stt

    monkeypatch.setattr(stt, "has_cuda_gpu", lambda: False)
    t, created = make(beam_size=3)
    t.transcribe(b"a")
    assert created[0].calls[0]["beam_size"] == 3
    assert stt._int_or_none("") is None
    assert stt._int_or_none("abc") is None
    assert stt._int_or_none("0") == 1


def test_warm_up_loads_and_runs_the_model_once():
    t, created = make()
    t.warm_up()
    assert t.ready
    assert len(created) == 1
    assert len(created[0].calls) == 1
    assert created[0].calls[0]["vad_filter"] is False


def test_partial_is_skipped_when_not_loaded_or_busy():
    t, created = make()
    assert t.transcribe(b"a", partial=True) is None  # model not loaded yet
    assert created == []
    t.transcribe(b"a")
    assert t.transcribe(b"a", partial=True) == "Quelle heure est-il ?"
    t._busy.acquire()
    try:
        assert t.transcribe(b"a", partial=True) is None
    finally:
        t._busy.release()
