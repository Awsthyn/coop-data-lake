"""Builds the configured provider from the environment (and .env, if present)."""

import os
from collections.abc import Mapping
from pathlib import Path

from lake.llm.base import LLMProvider
from lake.llm.errors import LLMConfigError
from lake.llm.gemini import GeminiProvider
from lake.llm.telemetry import CallLogger

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


def read_dotenv(path: Path) -> dict[str, str]:
    """KEY=value lines of a .env file (no interpolation); missing file -> empty."""
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def build_provider(
    call_logger: CallLogger,
    environ: Mapping[str, str] | None = None,
    dotenv: Path = Path(".env"),
) -> LLMProvider:
    """The provider named by LLM_PROVIDER (default gemini). Environment wins over .env."""
    settings = {**read_dotenv(dotenv), **(os.environ if environ is None else environ)}
    provider = settings.get("LLM_PROVIDER", "gemini").strip().lower() or "gemini"
    if provider == "gemini":
        api_key = settings.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise LLMConfigError(
                "falta GEMINI_API_KEY: configurala en el entorno o en .env (ver .env.example). "
                "Sin clave, se pueden revisar y probar las propuestas guardadas en "
                "config/mappings/proposed/."
            )
        model = settings.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
        return GeminiProvider(api_key=api_key, model=model, call_logger=call_logger)
    if provider == "fake":
        raise LLMConfigError(
            "LLM_PROVIDER=fake solo se usa en los tests (con respuestas guionadas); "
            "para proponer un contrato usá LLM_PROVIDER=gemini"
        )
    raise LLMConfigError(f"LLM_PROVIDER desconocido: {provider!r} (opciones: gemini, fake)")
