"""Gemini provider (google-genai SDK): structured output only.

The Gemini API free tier may use prompts to improve Google's models: only fictitious data
(headers and a sample of rows) is ever sent (ADR-004).
"""

from collections.abc import Callable

import httpx2
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

from lake.llm.errors import LLMError, LLMResponseError, QuotaExceededError, TransientLLMError
from lake.llm.retry import with_retries
from lake.llm.structured import parse_structured
from lake.llm.telemetry import CallLogger, CallRecorder, NullCallLogger, TokenUsage


def map_gemini_error(exc: BaseException) -> LLMError | None:
    """Translate a google-genai / transport exception into an LLM-layer error."""
    if isinstance(exc, genai_errors.APIError):
        if exc.code == 429 or exc.status == "RESOURCE_EXHAUSTED":
            return QuotaExceededError(f"Gemini quota exhausted: {exc.message}")
        if exc.code == 408 or exc.code >= 500:
            return TransientLLMError(f"Gemini server error {exc.code}: {exc.message}")
        return LLMError(f"Gemini API error {exc.code}: {exc.message}")
    if isinstance(exc, httpx2.TransportError):  # timeouts and connection failures
        return TransientLLMError(f"Gemini transport error: {type(exc).__name__}")
    return None


def _translate_errors[T](call: Callable[[], T]) -> T:
    try:
        return call()
    except Exception as exc:
        mapped = map_gemini_error(exc)
        if mapped is None:
            raise
        raise mapped from exc


def _text(response: types.GenerateContentResponse) -> str:
    candidates = response.candidates or []
    if not candidates or candidates[0].content is None:
        feedback = response.prompt_feedback
        reason = feedback.block_reason if feedback else None
        raise LLMResponseError(f"Gemini returned no content (block_reason={reason})")
    parts = candidates[0].content.parts or []
    return "".join(part.text for part in parts if part.text and not part.thought)


def _usage(metadata: types.GenerateContentResponseUsageMetadata | None) -> TokenUsage:
    if metadata is None:
        return TokenUsage()
    output: int | None = None
    if metadata.candidates_token_count is not None or metadata.thoughts_token_count is not None:
        output = (metadata.candidates_token_count or 0) + (metadata.thoughts_token_count or 0)
    return TokenUsage(input_tokens=metadata.prompt_token_count, output_tokens=output)


class GeminiProvider:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 120.0,
        client: genai.Client | None = None,
        call_logger: CallLogger | None = None,
    ) -> None:
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000)),
        )
        self._model = model
        self._recorder = CallRecorder(call_logger or NullCallLogger(), self.name)

    @property
    def name(self) -> str:
        return "gemini"

    @property
    def model(self) -> str:
        return self._model

    def generate_structured[T: BaseModel](
        self, prompt: str, schema: type[T], system: str | None = None
    ) -> T:
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
        )

        def call() -> types.GenerateContentResponse:
            return self._client.models.generate_content(  # pyright: ignore[reportUnknownMemberType]  # SDK union includes PIL.Image (not installed)
                model=self._model, contents=prompt, config=config
            )

        def logged() -> tuple[str, TokenUsage, str]:
            response = with_retries(lambda: _translate_errors(call))
            return (
                _text(response),
                _usage(response.usage_metadata),
                (response.model_version or self._model),
            )

        sent = len(prompt) + len(system or "")
        text = self._recorder.run(self._model, sent, logged)
        return parse_structured(text, schema)
