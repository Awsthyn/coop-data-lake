"""Exponential backoff for transient LLM failures."""

import random
import time
from collections.abc import Callable

from lake.llm.errors import TransientLLMError

MAX_RETRIES = 3
BASE_DELAY_SECONDS = 0.5
MAX_DELAY_SECONDS = 8.0

Sleep = Callable[[float], None]


def backoff_delay(attempt: int) -> float:
    """Delay before retry number `attempt` (0-based): 0.5s, 1s, 2s... plus jitter, capped."""
    delay = BASE_DELAY_SECONDS * (2**attempt)
    return min(delay + random.uniform(0, BASE_DELAY_SECONDS), MAX_DELAY_SECONDS)


def with_retries[T](
    call: Callable[[], T], *, max_retries: int = MAX_RETRIES, sleep: Sleep = time.sleep
) -> T:
    """Run `call`, retrying only `TransientLLMError`, at most `max_retries` extra times.

    Every other exception (including `QuotaExceededError`) propagates immediately.
    """
    attempt = 0
    while True:
        try:
            return call()
        except TransientLLMError:
            if attempt >= max_retries:
                raise
            sleep(backoff_delay(attempt))
            attempt += 1
