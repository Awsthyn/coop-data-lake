"""LLM provider layer: the only package that imports the Gemini SDK (`google.genai`).

Adapted from granos-copilot's app/llm, keeping only what this project uses: synchronous
`generate_structured(prompt, schema)` with Gemini and a deterministic fake, retries for
transient errors, quota errors that are not retried, and one telemetry row per call in
data/llm_calls.csv. Embeddings, streaming, tools and the Anthropic provider were removed.
"""

from lake.llm.base import LLMProvider
from lake.llm.errors import (
    LLMConfigError,
    LLMError,
    LLMResponseError,
    QuotaExceededError,
    TransientLLMError,
)
from lake.llm.factory import build_provider
from lake.llm.fake import FakeProvider, RecordedCall
from lake.llm.telemetry import (
    CallLogger,
    CsvCallLogger,
    InMemoryCallLogger,
    LLMCallRecord,
    NullCallLogger,
)

__all__ = [
    "CallLogger",
    "CsvCallLogger",
    "FakeProvider",
    "InMemoryCallLogger",
    "LLMCallRecord",
    "LLMConfigError",
    "LLMError",
    "LLMProvider",
    "LLMResponseError",
    "NullCallLogger",
    "QuotaExceededError",
    "RecordedCall",
    "TransientLLMError",
    "build_provider",
]
