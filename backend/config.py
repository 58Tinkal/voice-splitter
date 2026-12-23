"""Environment-driven settings for the Voice Splitter backend.

No secrets are hardcoded or logged. Every value can be injected directly in
tests via ``Settings(...)``; production reads environment variables through
:meth:`Settings.from_env`.

:meth:`Settings.from_env` also loads ``env/.env.backend`` resolved from the
repository root, regardless of the current working directory. Process
environment variables take precedence over values in the file.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
OPENAI_BASE_URL = "https://api.openai.com/v1"
GROQ_BASE_URL = "https://api.groq.com/openai/v1"

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ENV_FILE = REPO_ROOT / "env" / ".env.backend"


def _parse_env_file(path: Path) -> dict[str, str]:
    """Parse simple ``KEY=VALUE`` lines without mutating ``os.environ``."""
    if not path.is_file():
        return {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}

    values: dict[str, str] = {}
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def _env_value(name: str, file_values: Mapping[str, str]) -> str | None:
    """Return a process env value, falling back to the env file value."""
    raw = os.environ.get(name)
    if raw is None:
        raw = file_values.get(name)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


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
    whisper_language: str | None = None
    extractor_mode: str = "auto"
    extractor_api_key: str | None = None
    extractor_base_url: str | None = None
    extractor_model: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        file_values = _parse_env_file(BACKEND_ENV_FILE)

        gemini_key = _env_value("GEMINI_API_KEY", file_values)
        openai_key = _env_value("OPENAI_API_KEY", file_values)
        explicit_key = _env_value("EXTRACTOR_API_KEY", file_values)

        mode = (_env_value("VOICE_EXTRACTOR_MODE", file_values) or "auto").lower()
        api_key = explicit_key or gemini_key or openai_key
        base_url = _env_value("EXTRACTOR_BASE_URL", file_values)

        if not base_url:
            if explicit_key:
                base_url = OPENAI_BASE_URL
            elif gemini_key:
                base_url = GEMINI_OPENAI_BASE_URL
            else:
                base_url = OPENAI_BASE_URL

        model = _env_value("EXTRACTOR_MODEL", file_values)
        if not model:
            model = "gemini-2.5-flash" if gemini_key and not explicit_key else "gpt-4o-mini"

        return cls(
            database_url=(
                _env_value("DATABASE_URL", file_values) or "sqlite:///./voice_splitter.db"
            ),
            groq_api_key=_env_value("GROQ_API_KEY", file_values),
            groq_whisper_model=(
                _env_value("GROQ_WHISPER_MODEL", file_values) or "whisper-large-v3"
            ),
            groq_base_url=_env_value("GROQ_BASE_URL", file_values) or GROQ_BASE_URL,
            whisper_language=_env_value("WHISPER_LANGUAGE", file_values),
            extractor_mode=mode,
            extractor_api_key=api_key,
            extractor_base_url=base_url,
            extractor_model=model,
        )
