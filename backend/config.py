"""Environment-driven settings for the Voice Splitter backend.

No secrets are hardcoded or logged. Every value can be injected directly in
tests via ``Settings(...)``; production reads environment variables through
:meth:`Settings.from_env`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
OPENAI_BASE_URL = "https://api.openai.com/v1"
GROQ_BASE_URL = "https://api.groq.com/openai/v1"


@dataclass(frozen=True)
class Settings:
    """Runtime configuration.

    ``extractor_mode``:
      * ``"auto"`` – use the structured LLM extractor when an API key is
        configured, otherwise fall back to the deterministic offline extractor.
      * ``"llm"`` – require the structured LLM extractor.
      * ``"mock"`` – always use the deterministic offline extractor.
    """

    database_url: str = "sqlite:///./voice_splitter.db"
    groq_api_key: str | None = None
    groq_whisper_model: str = "whisper-large-v3"
    groq_base_url: str = GROQ_BASE_URL
    extractor_mode: str = "auto"
    extractor_api_key: str | None = None
    extractor_base_url: str | None = None
    extractor_model: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        gemini_key = os.getenv("GEMINI_API_KEY") or None
        openai_key = os.getenv("OPENAI_API_KEY") or None
        explicit_key = os.getenv("EXTRACTOR_API_KEY") or None

        mode = (os.getenv("VOICE_EXTRACTOR_MODE") or "auto").strip().lower()
        api_key = explicit_key or gemini_key or openai_key
        base_url = os.getenv("EXTRACTOR_BASE_URL") or None

        if not base_url:
            if explicit_key:
                base_url = OPENAI_BASE_URL
            elif gemini_key:
                base_url = GEMINI_OPENAI_BASE_URL
            else:
                base_url = OPENAI_BASE_URL

        model = os.getenv("EXTRACTOR_MODEL") or None
        if not model:
            model = "gemini-2.5-flash" if gemini_key and not explicit_key else "gpt-4o-mini"

        return cls(
            database_url=os.getenv("DATABASE_URL") or "sqlite:///./voice_splitter.db",
            groq_api_key=os.getenv("GROQ_API_KEY") or None,
            groq_whisper_model=os.getenv("GROQ_WHISPER_MODEL") or "whisper-large-v3",
            groq_base_url=os.getenv("GROQ_BASE_URL") or GROQ_BASE_URL,
            extractor_mode=mode,
            extractor_api_key=api_key,
            extractor_base_url=base_url,
            extractor_model=model,
        )
