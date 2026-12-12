"""Local speech-to-text with Whisper (faster-whisper).

The browser records the microphone and uploads the audio; this module turns
it into text on your own computer. It works in every browser (Chrome, Edge,
Firefox, Brave, Safari...) and the audio never leaves your machine.

The model is downloaded once on first use (from Hugging Face) and cached.
Model sizes: tiny, base, small, medium, large-v3, turbo...
Bigger is more accurate but slower. By default R.U.B.A.I picks "turbo" when an
NVIDIA GPU is available and "small" on a CPU.
"""

from __future__ import annotations

import io
import logging
import os
import threading
from typing import Any

from .config import settings

log = logging.getLogger(__name__)

# Uploads larger than this are rejected (about 10 minutes of compressed audio).
MAX_AUDIO_BYTES = 25 * 1024 * 1024


def has_cuda_gpu() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001 - no CUDA, missing package...
        return False


def default_model_size() -> str:
    """Best model for this machine: large-v3-turbo on a GPU, small on a CPU."""
    return "turbo" if has_cuda_gpu() else "small"


# A short example sentence in the user's language. Whisper uses it as a hint:
# it learns the assistant's name and writes proper punctuation.
PROMPTS = {
    "fr": "Bonjour R.U.B.A.I, est-ce que tu peux m'aider ? Merci beaucoup.",
    "en": "Hello R.U.B.A.I, can you help me? Thank you very much.",
    "es": "Hola R.U.B.A.I, ¿puedes ayudarme? Muchas gracias.",
    "de": "Hallo R.U.B.A.I, kannst du mir helfen? Vielen Dank.",
}

# Beam search tries several candidate sentences: a little more accurate,
# but on a CPU it is about twice as slow as greedy decoding (beam size 1).
GPU_BEAM_SIZE = 5
CPU_BEAM_SIZE = 1


# Segments Whisper itself rates as probably not speech are dropped.
NO_SPEECH_THRESHOLD = 0.6


def _int_or_none(value: str) -> int | None:
    try:
        return max(1, int(value))
    except ValueError:
        return None


class TranscriptionError(Exception):
    """A readable error to show to the user."""


class Transcriber:
    def __init__(
        self,
        model_size: str | None = None,
        language: str | None = None,
        model_factory: Any = None,
        decoder: Any = None,
        beam_size: int | None = None,
    ):
        self.model_size = model_size or settings.whisper_model or default_model_size()
        self.initial_prompt = settings.whisper_prompt or PROMPTS.get(
            (language or settings.language).split("-")[0].lower()
        )
        # Whisper wants a bare language code: "fr-FR" -> "fr".
        self.language = (language or settings.language).split("-")[0].lower() or None
        self._model_factory = model_factory
        self._decoder = decoder
        self._beam_size = beam_size or _int_or_none(settings.whisper_beam_size)
        self._on_gpu = False
        self._model: Any = None
        self._lock = threading.Lock()
        # One transcription at a time: live (partial) requests never queue up
        # behind each other or slow down the final one.
        self._busy = threading.Lock()

    # ------------------------------------------------------------- model
    def _load(self) -> Any:
        with self._lock:
            if self._model is None:
                factory = self._model_factory
                if factory is None:
                    from faster_whisper import WhisperModel

                    factory = WhisperModel
                log.info(
                    "Loading Whisper model %r (first time: download)...",
                    self.model_size,
                )
                # Like OpenJarvis: float16 on an NVIDIA GPU (fast and precise),
                # int8 on a CPU (low memory), using the CPU cores available.
                self._on_gpu = has_cuda_gpu()
                if self._on_gpu:
                    options = {"device": "cuda", "compute_type": "float16"}
                else:
                    cores = os.cpu_count() or 4
                    options = {
                        "device": "cpu",
                        "compute_type": "int8",
                        "cpu_threads": min(cores, 8),
                    }
                self._model = factory(self.model_size, **options)
                log.info("Whisper model %r ready.", self.model_size)
            return self._model

    @property
    def beam_size(self) -> int:
        if self._beam_size:
            return self._beam_size
        return GPU_BEAM_SIZE if self._on_gpu else CPU_BEAM_SIZE

    def warm_up(self) -> None:
        """Run one tiny transcription so the first real one is not slower."""
        import numpy

        model = self._load()
        segments, _info = model.transcribe(
            numpy.zeros(16000, dtype=numpy.float32),
            language=self.language,
            beam_size=1,
            vad_filter=False,
        )
        list(segments)

    def preload_in_background(self) -> None:
        """Load (download if needed) and warm up the model without blocking startup."""

        def run() -> None:
            try:
                self.warm_up()
            except Exception:  # noqa: BLE001 - reported again on first use
                log.exception("Could not load the Whisper model")

        threading.Thread(target=run, daemon=True).start()

    @property
    def ready(self) -> bool:
        return self._model is not None

    # -------------------------------------------------------- transcribe
    def transcribe(self, audio: bytes, partial: bool = False) -> str | None:
        """Turn a recording into text.

        partial=True is for the live preview while the user is still talking:
        it returns None (skipped) instead of waiting when Whisper is busy or
        not loaded yet.
        """
        if partial:
            if not self.ready or not self._busy.acquire(blocking=False):
                return None
        else:
            self._busy.acquire()
        try:
            return self._transcribe(audio)
        finally:
            self._busy.release()

    def _transcribe(self, audio: bytes) -> str:
        if not audio:
            raise TranscriptionError("No audio received.")
        if len(audio) > MAX_AUDIO_BYTES:
            raise TranscriptionError("Recording too long.")

        try:
            samples = self._decode(audio)
        except Exception as e:  # noqa: BLE001 - any decoding failure
            raise TranscriptionError(f"Could not read the recording ({e}).") from e

        try:
            model = self._load()
        except Exception as e:  # noqa: BLE001 - missing package, download failure...
            raise TranscriptionError(
                f"Could not load the Whisper model {self.model_size!r} ({e})."
            ) from e

        segments, _info = model.transcribe(
            samples,
            # Forcing the language (from RUBAI_LANGUAGE) avoids wrong guesses
            # on short sentences.
            language=self.language,
            beam_size=self.beam_size,
            # Timestamps are not needed: fewer tokens to generate.
            without_timestamps=True,
            # Each question is short and independent: don't let the model
            # loop on its own previous text.
            condition_on_previous_text=False,
            initial_prompt=self.initial_prompt,
            # Skip silences: faster, and avoids "hallucinated" words.
            vad_filter=True,
            vad_parameters={
                "threshold": 0.5,
                "min_silence_duration_ms": 500,
                "speech_pad_ms": 200,
            },
        )
        kept = [
            s.text.strip()
            for s in segments
            if getattr(s, "no_speech_prob", 0.0) < NO_SPEECH_THRESHOLD
        ]
        return " ".join(t for t in kept if t).strip()

    def _decode(self, audio: bytes) -> Any:
        decoder = self._decoder
        if decoder is None:
            from faster_whisper import decode_audio

            decoder = decode_audio
        # Decodes webm/ogg/mp4/wav... to 16 kHz mono (bundled FFmpeg via PyAV).
        return decoder(io.BytesIO(audio), sampling_rate=16000)
