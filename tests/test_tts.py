import asyncio

import pytest

from rubai import tts


class FakeCommunicate:
    calls = []

    def __init__(self, text, voice, **kwargs):
        FakeCommunicate.calls.append((text, voice))
        FakeCommunicate.options = kwargs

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
    assert tts.default_voice("fr-FR") == tts.JARVIS_FR
    assert tts.is_known_voice("fr-FR-HenriNeural")
    assert not tts.is_known_voice("../../etc/passwd")


def test_unknown_language_falls_back_to_english():
    assert tts.voices_for("ja-JP")[0]["id"] == tts.JARVIS_EN


def test_jarvis_style_is_a_lower_stock_voice():
    audio = asyncio.run(tts.synthesize("Bonjour", tts.JARVIS_FR, FakeCommunicate))
    assert audio == b"ID3mp3"
    assert FakeCommunicate.calls[-1] == ("Bonjour", "fr-FR-HenriNeural")
    assert FakeCommunicate.options["pitch"].startswith("-")
    assert tts.is_known_voice(tts.JARVIS_FR)
    assert tts.voices_for("en-US")[0]["id"] == tts.JARVIS_EN


def test_audio_is_streamed_piece_by_piece():
    async def collect():
        return [
            p
            async for p in tts.stream_speech("Bonjour", tts.JARVIS_FR, FakeCommunicate)
        ]

    assert asyncio.run(collect()) == [b"ID3", b"mp3"]


def test_streamed_voice_errors():
    async def collect(text, communicate):
        return [
            p async for p in tts.stream_speech(text, "fr-FR-HenriNeural", communicate)
        ]

    with pytest.raises(tts.SpeechError):
        asyncio.run(collect("Bonjour", BrokenCommunicate))
    with pytest.raises(tts.SpeechError):
        asyncio.run(collect("  ", FakeCommunicate))
