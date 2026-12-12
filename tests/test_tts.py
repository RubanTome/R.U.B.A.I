import asyncio

import pytest

from rubai import tts


class FakeCommunicate:
    calls = []

    def __init__(self, text, voice, **kwargs):
        FakeCommunicate.calls.append((text, voice))

    async def stream(self):
        yield {"type": "WordBoundary"}
        yield {"type": "audio", "data": b"ID3"}
        yield {"type": "audio", "data": b"mp3"}


class BrokenCommunicate(FakeCommunicate):
    async def stream(self):
        raise OSError("no network")
        yield  # pragma: no cover


def test_synthesize_collects_audio_chunks():
    audio = asyncio.run(tts.synthesize("Bonjour", "fr-FR-HenriNeural", FakeCommunicate))
    assert audio == b"ID3mp3"
    assert FakeCommunicate.calls[-1] == ("Bonjour", "fr-FR-HenriNeural")


def test_network_error_is_a_speech_error():
    with pytest.raises(tts.SpeechError):
        asyncio.run(tts.synthesize("Bonjour", "fr-FR-HenriNeural", BrokenCommunicate))


def test_empty_text():
    with pytest.raises(tts.SpeechError):
        asyncio.run(tts.synthesize("  ", "fr-FR-HenriNeural", FakeCommunicate))


def test_french_voices_have_both_genders():
    voices = tts.voices_for("fr-FR")
    assert {v["gender"] for v in voices} == {"female", "male"}
    assert tts.default_voice("fr-FR") == "fr-FR-DeniseNeural"
    assert tts.is_known_voice("fr-FR-HenriNeural")
    assert not tts.is_known_voice("../../etc/passwd")


def test_unknown_language_falls_back_to_english():
    assert tts.voices_for("ja-JP")[0]["id"].startswith("en-")
