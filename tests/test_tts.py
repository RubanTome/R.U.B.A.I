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
    audio = asyncio.run(
        tts.synthesize("Bonjour", "fr-CA-SylvieNeural", FakeCommunicate)
    )
    assert audio == b"ID3mp3"
    assert FakeCommunicate.calls[-1] == ("Bonjour", "fr-CA-SylvieNeural")


def test_network_error_is_a_speech_error():
    with pytest.raises(tts.SpeechError):
        asyncio.run(tts.synthesize("Bonjour", "fr-FR-HenriNeural", BrokenCommunicate))


def test_empty_text():
    with pytest.raises(tts.SpeechError):
        asyncio.run(tts.synthesize("  ", "fr-FR-HenriNeural", FakeCommunicate))


def test_french_voices_have_both_genders():
    voices = tts.voices_for("fr-FR")
    assert {v["gender"] for v in voices} == {"female", "male"}
    assert tts.default_voice("fr-FR") == tts.ELOISE
    # An older voice name saved in the settings still works.
    assert tts.is_known_voice("fr-FR-HenriNeural")
    assert not tts.is_known_voice("../../etc/passwd")


def test_unknown_language_falls_back_to_english():
    assert tts.voices_for("ja-JP") == tts.voices_for("en-US")


def test_jarvis_style_is_a_lower_stock_voice():
    audio = asyncio.run(tts.synthesize("Bonjour", tts.JARVIS_FR, FakeCommunicate))
    assert audio == b"ID3mp3"
    assert FakeCommunicate.calls[-1] == ("Bonjour", "fr-FR-YvesNeural")
    assert FakeCommunicate.options["pitch"].startswith("-")
    assert tts.is_known_voice(tts.JARVIS_FR)


def test_eloise_is_the_listed_yvette_voice():
    asyncio.run(tts.synthesize("Bonjour", tts.ELOISE, FakeCommunicate))
    assert FakeCommunicate.calls[-1] == ("Bonjour", "fr-FR-YvetteNeural")
    assert FakeCommunicate.options["rate"] == "+5%"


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


def test_a_slow_voice_service_is_asked_a_second_time():
    delays = [5.0, 0.0]  # the first request hangs, the second is quick
    calls = []

    class Slow:
        def __init__(self, text, voice, rate, pitch):
            self.delay = delays[len(calls)]
            calls.append(text)

        async def stream(self):
            await asyncio.sleep(self.delay)
            yield {"type": "audio", "data": f"audio{len(calls)}".encode()}
            yield {"type": "audio", "data": b"-end"}

    async def collect():
        start = asyncio.get_running_loop().time()
        pieces = [p async for p in tts.stream_speech("Bonjour", "x", Slow, 0.05)]
        return pieces, asyncio.get_running_loop().time() - start

    pieces, took = asyncio.run(collect())
    assert len(calls) == 2
    assert b"".join(pieces).endswith(b"-end")
    assert took < 1


def test_a_quick_voice_service_is_asked_once():
    calls = []

    class Quick:
        def __init__(self, *args, **kwargs):
            calls.append(1)

        async def stream(self):
            yield {"type": "audio", "data": b"a"}

    async def collect():
        return [p async for p in tts.stream_speech("Bonjour", "x", Quick, 0.5)]

    assert asyncio.run(collect()) == [b"a"]
    assert len(calls) == 1


def test_names_are_said_as_words():
    assert tts.speakable("Je suis R.U.B.A.I.") == "Je suis Rubaï."
    assert (
        tts.speakable("RUBAI, comme J.A.R.V.I.S ou JARVIS")
        == "Rubaï, comme Jarvis ou Jarvis"
    )
    assert tts.speakable("Rubaiyat et rubber") == "Rubaiyat et rubber"


def test_names_are_fixed_before_speaking():
    asyncio.run(tts.synthesize("Ici R.U.B.A.I.", "fr-FR-HenriNeural", FakeCommunicate))
    assert FakeCommunicate.calls[-1][0] == "Ici Rubaï."
