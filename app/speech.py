"""Speech provider boundary for the browser and future Android application.

ElevenLabs is preferred whenever its key is configured. Groq Whisper and Edge TTS
remain graceful fallbacks, so a missing premium provider never breaks the app.
"""
import asyncio
import importlib.util

import httpx

from . import config

EXT = {"audio/webm": "webm", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/ogg": "ogg",
       "audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3", "audio/aac": "aac"}
WHISPER_LANG = {"en": "en", "hi": "hi", "gu": "gu", "fr": "fr", "hinglish": "hi"}
PROMPT = {"hinglish": "Aaj main office gaya tha, phir dinner kiya. Kal ka plan kya hai?"}
MAX_AUDIO_BYTES = 10 * 1024 * 1024


class SpeechError(Exception):
    """Carries a message that is safe to show the learner."""


def stt_available() -> bool:
    return bool(config.elevenlabs_key() or config.groq_key())


def tts_available() -> bool:
    return bool(config.elevenlabs_key() and config.elevenlabs_voice("en")) or (
        config.tts_provider() == "edge" and importlib.util.find_spec("edge_tts") is not None
    )


def stt_provider() -> str:
    return "elevenlabs" if config.elevenlabs_key() else "groq" if config.groq_key() else ""


def tts_provider() -> str:
    if config.elevenlabs_key() and config.elevenlabs_voice("en"):
        return "elevenlabs"
    return "edge" if config.tts_provider() == "edge" and importlib.util.find_spec("edge_tts") else "browser"


async def transcribe(audio: bytes, content_type: str, language: str) -> str:
    if not stt_available():
        raise SpeechError("Speech recognition needs ELEVENLABS_API_KEY or GROQ_API_KEY on the server.")
    if not audio:
        raise SpeechError("No audio was received.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise SpeechError("That recording is too long. Keep each answer short.")
    ctype = (content_type or "audio/webm").split(";")[0].strip().lower()
    if config.elevenlabs_key():
        return await _transcribe_elevenlabs(audio, ctype, language)
    data = {"model": config.groq_stt_model(), "language": WHISPER_LANG.get(language, "en"),
            "response_format": "json", "temperature": "0"}
    if PROMPT.get(language):
        data["prompt"] = PROMPT[language]
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            r = await client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": "Bearer " + config.groq_key()},
                data=data, files={"file": (f"audio.{EXT.get(ctype, 'webm')}", audio, ctype)},
            )
    except Exception as e:
        raise SpeechError("Could not reach the speech service.") from e
    if r.status_code == 429:
        raise SpeechError("The free speech limit was reached for now. Wait a minute or type your answer.")
    if r.status_code != 200:
        raise SpeechError("The speech service could not read that recording.")
    return str(r.json().get("text", "")).strip()


async def _transcribe_elevenlabs(audio: bytes, content_type: str, language: str) -> str:
    data = {"model_id": config.elevenlabs_stt_model(), "language_code": WHISPER_LANG.get(language, "en")}
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            r = await client.post(
                "https://api.elevenlabs.io/v1/speech-to-text",
                headers={"xi-api-key": config.elevenlabs_key()},
                data=data,
                files={"file": (f"audio.{EXT.get(content_type, 'webm')}", audio, content_type)},
            )
    except Exception as e:
        raise SpeechError("Could not reach the speech service.") from e
    if r.status_code == 429:
        raise SpeechError("The speech limit was reached for now. Wait a minute or type your answer.")
    if r.status_code != 200:
        raise SpeechError("The speech service could not read that recording.")
    return str(r.json().get("text", "")).strip()


async def synthesize(text: str, language: str) -> bytes:
    if config.elevenlabs_key() and config.elevenlabs_voice(language):
        return await _synthesize_elevenlabs(text, language)
    if not tts_available():
        raise SpeechError("Neural voices are not enabled on the server.")
    import edge_tts  # imported late: it is an optional dependency

    async def run() -> bytes:
        buf = bytearray()
        async for chunk in edge_tts.Communicate(text[:600], config.edge_voice(language)).stream():
            if chunk.get("type") == "audio":
                buf += chunk["data"]
        return bytes(buf)
    try:
        audio = await asyncio.wait_for(run(), timeout=15)
    except Exception as e:
        raise SpeechError("The neural voice did not answer.") from e
    if not audio:
        raise SpeechError("The neural voice returned no audio.")
    return audio


async def _synthesize_elevenlabs(text: str, language: str) -> bytes:
    voice_id = config.elevenlabs_voice(language)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": config.elevenlabs_key()},
                json={"text": text[:600], "model_id": config.elevenlabs_tts_model()},
            )
    except Exception as e:
        raise SpeechError("Could not reach the voice service.") from e
    if r.status_code == 429:
        raise SpeechError("The voice limit was reached for now. Try again shortly.")
    if r.status_code != 200 or not r.content:
        raise SpeechError("The voice service could not create audio.")
    return r.content
