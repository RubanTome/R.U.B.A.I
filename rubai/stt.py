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
import threading
from typing import Any

from .config import settings

log = logging.getLogger(__name__)

# Uploads larger than this are rejected (about 10 minutes of compressed audio).
MAX_AUDIO_BYTES = 25 * 1024 * 1024


def default_model_size() -> str:
    """Best model for this machine: large-v3-turbo on a GPU, small on a CPU."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "turbo"
    except Exception:  # noqa: BLE001 - no CUDA, missing package...
        pass
    return "small"


class TranscriptionError(Exception):
    """A readable error to show to the user."""


class Transcriber:
    def __init__(
        self,
        model_size: str | None = None,
        language: str | None = None,
        model_factory: Any = None,
        decoder: Any = None,
    ):
        self.model_size = model_size or settings.whisper_model or default_model_size()
        # Whisper wants a bare language code: "fr-FR" -> "fr".
        self.language = (language or settings.language).split("-")[0].lower() or None
        self._model_factory = model_factory
        self._decoder = decoder
        self._model: Any = None
        self._lock = threading.Lock()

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
                # device="auto" uses an NVIDIA GPU when available, else the CPU.
                # int8 keeps memory low and is fast on a CPU.
                self._model = factory(
                    self.model_size, device="auto", compute_type="int8"
                )
                log.info("Whisper model %r ready.", self.model_size)
            return self._model

    def preload_in_background(self) -> None:
        """Load (and download if needed) the model without blocking startup."""

        def run() -> None:
            try:
                self._load()
            except Exception:  # noqa: BLE001 - reported again on first use
                log.exception("Could not load the Whisper model")

        threading.Thread(target=run, daemon=True).start()

    @property
    def ready(self) -> bool:
        return self._model is not None

    # -------------------------------------------------------- transcribe
    def transcribe(self, audio: bytes) -> str:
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
            beam_size=5,
            # Each question is short and independent: don't let the model
            # loop on its own previous text.
            condition_on_previous_text=False,
            # Skip silences: faster, and avoids "hallucinated" words.
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
        )
        return " ".join(s.text.strip() for s in segments).strip()

    def _decode(self, audio: bytes) -> Any:
        decoder = self._decoder
        if decoder is None:
            from faster_whisper import decode_audio

            decoder = decode_audio
        # Decodes webm/ogg/mp4/wav... to 16 kHz mono (bundled FFmpeg via PyAV).
        return decoder(io.BytesIO(audio), sampling_rate=16000)
