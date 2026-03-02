"""
agent/voice.py — Speech-to-Text (Whisper) and Text-to-Speech (OpenAI TTS).
"""
import os
import io
import tempfile
from openai import AsyncOpenAI

_client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))


async def transcribe_audio(audio_bytes: bytes, mime_type: str = "audio/webm") -> str:
    """
    Convert raw audio bytes → text using OpenAI Whisper.

    audio_bytes: raw audio data (webm, mp4, wav, ogg, etc.)
    mime_type:   the MIME type from the browser (used to pick file extension)
    Returns:     transcribed text string
    """
    ext_map = {
        "audio/webm": ".webm",
        "audio/mp4": ".mp4",
        "audio/ogg": ".ogg",
        "audio/wav": ".wav",
        "audio/mpeg": ".mp3",
    }
    ext = ext_map.get(mime_type, ".webm")

    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name

    try:
        with open(tmp_path, "rb") as f:
            transcript = await _client.audio.transcriptions.create(
                model="whisper-1",
                file=f,
                response_format="text",
            )
        return transcript.strip()
    finally:
        os.unlink(tmp_path)


async def synthesize_speech(text: str, voice: str = "nova") -> bytes:
    """
    Convert text → speech MP3 bytes using OpenAI TTS.

    voice options: alloy, echo, fable, onyx, nova, shimmer
    'nova' is warm and friendly — good for shopping assistant.
    Returns: MP3 audio bytes
    """
    response = await _client.audio.speech.create(
        model="tts-1",
        voice=voice,
        input=text,
        response_format="mp3",
    )
    return response.content


async def synthesize_speech_stream(text: str, voice: str = "nova"):
    """
    Stream TTS audio chunks (for lower-latency playback).
    Yields: bytes chunks of MP3 audio
    """
    async with _client.audio.speech.with_streaming_response.create(
        model="tts-1-hd",
        voice=voice,
        input=text,
        response_format="mp3",
    ) as response:
        async for chunk in response.iter_bytes(chunk_size=4096):
            yield chunk
