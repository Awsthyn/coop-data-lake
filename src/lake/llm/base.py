"""The provider interface. Everything outside `lake.llm` talks to models only through it."""

from typing import Protocol

from pydantic import BaseModel


class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    def generate_structured[T: BaseModel](
        self, prompt: str, schema: type[T], system: str | None = None
    ) -> T:
        """Return an instance of `schema` filled by the model.

        The provider asks for JSON constrained to the schema and validates the answer with
        Pydantic. Raises `LLMResponseError` when the output does not validate; it is never
        repaired or partially accepted.
        """
        ...
