"""Azure Speech (speech-to-text and text-to-speech) via REST. Keys stay on the server."""
from __future__ import annotations

from xml.sax.saxutils import escape

import httpx

from .config import Settings


class SpeechError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


class SpeechClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.s = settings
        self.http = http or httpx.Client(timeout=30)

    def _require(self) -> None:
        if not self.s.speech_enabled:
            raise SpeechError("Voice is unavailable: AZURE_SPEECH_KEY and AZURE_SPEECH_REGION are not set.", 503)

    def transcribe(self, wav: bytes) -> str:
        """Short-audio recognition (≤60 s). Expects 16 kHz mono 16-bit PCM WAV (the browser converts)."""
        self._require()
        if len(wav) > self.s.max_audio_bytes:
            raise SpeechError("That recording is too long. Keep answers under about a minute.", 413)
        if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            raise SpeechError("Audio must be WAV.", 415)
        url = (f"https://{self.s.azure_speech_region}.stt.speech.microsoft.com/speech/recognition/"
               "conversation/cognitiveservices/v1")
        try:
            resp = self.http.post(
                url,
                params={"language": self.s.azure_speech_language, "format": "simple"},
                headers={"Ocp-Apim-Subscription-Key": self.s.azure_speech_key,
                         "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
                         "Accept": "application/json"},
                content=wav,
            )
        except httpx.HTTPError as exc:
            raise SpeechError("Couldn't reach Azure Speech. Try again, or type your answer.") from exc
        if resp.status_code in (401, 403):
            raise SpeechError("Azure Speech rejected the credentials. Check AZURE_SPEECH_KEY / REGION.", 503)
        if resp.status_code == 429:
            raise SpeechError("Azure Speech free-tier limit reached. Type your answer for now.", 429)
        if resp.status_code >= 400:
            raise SpeechError("Azure Speech couldn't process that recording.")
        data = resp.json()
        status = data.get("RecognitionStatus")
        if status == "Success":
            return (data.get("DisplayText") or "").strip()
        if status in ("NoMatch", "InitialSilenceTimeout", "BabbleTimeout"):
            raise SpeechError("I couldn't hear any speech. Check your microphone and try again.", 422)
        raise SpeechError("Speech recognition failed. Try again, or type your answer.", 422)

    def synthesize(self, text: str) -> bytes:
        self._require()
        text = text.strip()[: self.s.max_tts_chars]
        if not text:
            raise SpeechError("Nothing to read aloud.", 400)
        voice = self.s.azure_speech_voice
        lang = self.s.azure_speech_language
        ssml = (f"<speak version='1.0' xml:lang='{escape(lang)}'><voice name='{escape(voice)}'>"
                f"{escape(text)}</voice></speak>")
        url = f"https://{self.s.azure_speech_region}.tts.speech.microsoft.com/cognitiveservices/v1"
        try:
            resp = self.http.post(
                url,
                headers={"Ocp-Apim-Subscription-Key": self.s.azure_speech_key,
                         "Content-Type": "application/ssml+xml",
                         "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                         "User-Agent": "skillloop"},
                content=ssml.encode("utf-8"),
            )
        except httpx.HTTPError as exc:
            raise SpeechError("Couldn't reach Azure Speech for playback.") from exc
        if resp.status_code in (401, 403):
            raise SpeechError("Azure Speech rejected the credentials. Check AZURE_SPEECH_KEY / REGION.", 503)
        if resp.status_code == 429:
            raise SpeechError("Azure Speech free-tier limit reached. Read the text instead for now.", 429)
        if resp.status_code >= 400:
            raise SpeechError("Azure Speech couldn't read that aloud.")
        return resp.content
