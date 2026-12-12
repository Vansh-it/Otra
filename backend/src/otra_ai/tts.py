"""Provider-neutral text-to-speech.

No provider, model or voice is guessed. The adapter speaks the OpenAI-compatible
``POST /audio/speech`` shape, which is what the configuration in
``.env.example`` targets; if the owner's provider differs, only this class
needs an implementation. Until ``TTS_ENABLED`` plus base URL, model and voice
are configured, the endpoint returns an honest 503 and the frontend falls back
to browser speech synthesis.
"""

from __future__ import annotations

import hashlib

import httpx

from .cache import TTLCache
from .errors import TTSUnavailable
from .settings import AISettings

_ALLOWED_TYPES = ("audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav", "audio/ogg", "audio/aac")
_MEDIA_BY_FORMAT = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "aac": "audio/aac",
}


class SpeechService:
    def __init__(self, settings: AISettings, client: httpx.AsyncClient, cache: TTLCache) -> None:
        self.settings = settings
        self._client = client
        self._cache = cache

    @property
    def configured(self) -> bool:
        return self.settings.tts_configured

    def _cache_key(self, text: str) -> str:
        material = "|".join(
            [
                hashlib.sha256(text.encode("utf-8")).hexdigest(),
                self.settings.tts_model,
                self.settings.tts_voice_id,
                self.settings.tts_language,
                self.settings.tts_audio_format,
            ]
        )
        return "tts:" + hashlib.sha256(material.encode("utf-8")).hexdigest()

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        if not self.configured:
            raise TTSUnavailable("Audio narration is not configured.")

        cleaned = text.strip()
        if not cleaned:
            raise TTSUnavailable("There is no text to narrate.")
        if len(cleaned) > self.settings.tts_max_chars:
            raise TTSUnavailable("This passage is too long to narrate in one request.")

        key = self._cache_key(cleaned)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        fmt = self.settings.tts_audio_format.lower()
        payload = {
            "model": self.settings.tts_model,
            "input": cleaned,
            "voice": self.settings.tts_voice_id,
            "response_format": fmt,
        }
        headers = {"Content-Type": "application/json"}
        api_key = self.settings.tts_api_key.get_secret_value()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        url = self.settings.tts_base_url.rstrip("/") + "/audio/speech"
        try:
            response = await self._client.post(
                url,
                json=payload,
                headers=headers,
                timeout=self.settings.tts_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise TTSUnavailable("Audio narration timed out.") from exc
        except httpx.HTTPError as exc:
            raise TTSUnavailable("Audio narration is unavailable.") from exc

        if response.status_code >= 400:
            raise TTSUnavailable("Audio narration is unavailable.")

        content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
        if content_type and content_type not in _ALLOWED_TYPES:
            raise TTSUnavailable("The speech provider returned an unsupported audio format.")
        audio = response.content
        if not audio:
            raise TTSUnavailable("The speech provider returned empty audio.")
        if len(audio) > self.settings.tts_max_bytes:
            raise TTSUnavailable("The generated audio exceeded the size limit.")

        media_type = content_type or _MEDIA_BY_FORMAT.get(fmt, "audio/mpeg")
        self._cache.set(key, (audio, media_type))
        return audio, media_type
