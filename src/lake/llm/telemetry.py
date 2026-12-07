"""Per-call LLM telemetry, appended to data/llm_calls.csv.

One row per logical call (after retries): date, provider, model, input and output tokens,
latency, ok, error class and the number of characters sent (to check how much data left).
"""

import csv
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

logger = logging.getLogger(__name__)

Clock = Callable[[], float]


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Token counts as reported by the provider; None when it does not report them."""

    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class LLMCallRecord:
    fecha: str  # ISO 8601, UTC
    proveedor: str
    modelo: str
    tokens_entrada: int | None
    tokens_salida: int | None
    latencia_ms: int
    ok: bool
    error: str | None
    caracteres_enviados: int


class CallLogger(Protocol):
    def record(self, call: LLMCallRecord) -> None: ...


class NullCallLogger:
    def record(self, call: LLMCallRecord) -> None:
        return None


class InMemoryCallLogger:
    def __init__(self) -> None:
        self.records: list[LLMCallRecord] = []

    def record(self, call: LLMCallRecord) -> None:
        self.records.append(call)


class CsvCallLogger:
    """Appends one row per call; writes the header when the file is new."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def record(self, call: LLMCallRecord) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=[f.name for f in fields(LLMCallRecord)])
            if new:
                writer.writeheader()
            writer.writerow(asdict(call))


class CallRecorder:
    """Times one provider's calls and records them. A failing logger never breaks a call."""

    def __init__(self, call_logger: CallLogger, provider: str, clock: Clock = time.perf_counter):
        self._logger = call_logger
        self._provider = provider
        self._clock = clock

    def run[T](
        self, model: str, sent_chars: int, call: Callable[[], tuple[T, TokenUsage, str]]
    ) -> T:
        """Run `call` (returning result, usage and the model that answered) and record it."""
        started = self._clock()
        try:
            result, usage, answered_by = call()
        except Exception as exc:
            self._emit(model, sent_chars, started, TokenUsage(), exc)
            raise
        self._emit(answered_by, sent_chars, started, usage, None)
        return result

    def _emit(
        self,
        model: str,
        sent_chars: int,
        started: float,
        usage: TokenUsage,
        error: BaseException | None,
    ) -> None:
        record = LLMCallRecord(
            fecha=datetime.now(UTC).isoformat(timespec="seconds"),
            proveedor=self._provider,
            modelo=model,
            tokens_entrada=usage.input_tokens,
            tokens_salida=usage.output_tokens,
            latencia_ms=max(0, round((self._clock() - started) * 1000)),
            ok=error is None,
            error=type(error).__name__ if error is not None else None,
            caracteres_enviados=sent_chars,
        )
        try:
            self._logger.record(record)
        except Exception:
            logger.exception("Failed to record LLM call telemetry")
