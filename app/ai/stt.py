"""Voice notes -> text with Sarvam's Indian-language speech model (POST /speech-to-text, < 30 s audio)."""

import logging
from typing import Protocol

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)
SARVAM_URL = "https://api.sarvam.ai/speech-to-text"
LANG_FROM_BCP47 = {"en-IN": "en", "hi-IN": "hi", "ta-IN": "ta", "te-IN": "te"}


class STTError(Exception):
    pass


class STT(Protocol):
    def transcribe(self, audio: bytes, mime: str) -> tuple[str, str | None]: ...


class SarvamSTT:
    def __init__(self, api_key: str, model: str, http: httpx.Client | None = None):
        self.api_key, self.model = api_key, model
        self.http = http or httpx.Client(timeout=30)

    def transcribe(self, audio: bytes, mime: str) -> tuple[str, str | None]:
        """Returns (transcript, language) where language is one of our codes or None."""
        ext = "ogg" if "ogg" in mime or "opus" in mime else mime.split("/")[-1].split(";")[0]
        try:
            r = self.http.post(
                SARVAM_URL, headers={"api-subscription-key": self.api_key},
                data={"model": self.model, "language_code": "unknown", "mode": "transcribe"},
                files={"file": (f"voice.{ext}", audio, mime.split(";")[0])},
            )
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise STTError(str(e)) from e
        body = r.json()
        text = (body.get("transcript") or "").strip()
        if not text:
            raise STTError("empty transcript")
        return text, LANG_FROM_BCP47.get(body.get("language_code") or "")


def get_stt() -> STT | None:
    s = get_settings()
    return SarvamSTT(s.sarvam_api_key, s.sarvam_stt_model) if s.sarvam_api_key else None
