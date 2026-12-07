"""Deterministic in-memory provider for tests. Never touches the network."""

import json
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from lake.llm.structured import parse_structured
from lake.llm.telemetry import CallLogger, CallRecorder, NullCallLogger, TokenUsage

ScriptedStructured = BaseModel | Mapping[str, Any] | str


class FakeScriptExhaustedError(AssertionError):
    """A test asked the fake for more structured outputs than it was given."""


@dataclass(frozen=True, slots=True)
class RecordedCall:
    """One call made to the fake: exactly what would have been sent to a real model."""

    prompt: str
    system: str | None
    schema: type[BaseModel]


class FakeProvider:
    """Scripted `generate_structured` answers, validated like a real provider's.

    Each scripted answer is a model instance, a dict or a raw JSON string; one that does not
    match the schema raises `LLMResponseError`. Token counts are word counts.
    """

    def __init__(
        self,
        *,
        structured_responses: Sequence[ScriptedStructured] = (),
        call_logger: CallLogger | None = None,
    ) -> None:
        self._responses = deque(structured_responses)
        self._recorder = CallRecorder(call_logger or NullCallLogger(), self.name)
        self.calls: list[RecordedCall] = []

    @property
    def name(self) -> str:
        return "fake"

    @property
    def model(self) -> str:
        return "fake-model"

    def generate_structured[T: BaseModel](
        self, prompt: str, schema: type[T], system: str | None = None
    ) -> T:
        self.calls.append(RecordedCall(prompt, system, schema))
        if not self._responses:
            raise FakeScriptExhaustedError(
                f"FakeProvider has no scripted structured response left for {schema.__name__}"
            )
        scripted = self._responses.popleft()
        match scripted:
            case BaseModel():
                text = scripted.model_dump_json()
            case str():
                text = scripted
            case _:
                text = json.dumps(dict(scripted))

        def call() -> tuple[str, TokenUsage, str]:
            usage = TokenUsage(len((system or "").split()) + len(prompt.split()), len(text.split()))
            return text, usage, self.model

        raw = self._recorder.run(self.model, len(prompt) + len(system or ""), call)
        return parse_structured(raw, schema)
