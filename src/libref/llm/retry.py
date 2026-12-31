"""Retry policy, blueprint llm-suite-common/retry; all three transport paths share one driver."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime


@dataclass(frozen=True)
class RetryAttempt:
    """Description of a single retry scheduling, consumed by observation callbacks."""

    attempt: int
    max_retries: int
    delay_ms: int
    reason: str


def _declared_default(name: str):
    """Resolve a settings-declared default so this leaf keeps no second copy of it."""
    from libref.config import setting_or_default

    return setting_or_default(None, name)


@dataclass(frozen=True)
class RetryPolicy:
    """Max attempts plus base delay plus exponential backoff; Retry-After hints act as a delay floor.

    Rate-limited failures additionally keep retrying until the cumulative
    wait reaches ``rate_limit_span_seconds``: a per-minute quota window does
    not clear inside a few seconds of backoff, so the ordinary attempt budget
    would exhaust long before the limit resets. The computed delay is capped
    by ``max_delay`` so the span is spent on many probes, not one long sleep;
    a Retry-After hint may still exceed the cap.
    """

    max_retries: int = _declared_default("llm_max_retries")  # type: ignore[assignment]
    base_delay: float = _declared_default("llm_retry_base_delay_seconds")  # type: ignore[assignment]
    exponential: bool = True
    max_delay: float = 30.0
    rate_limit_span_seconds: float = 120.0

    def delay_for_attempt(self, attempt: int, floor_ms: int = 0) -> float:
        """Seconds to wait before the given retry; numbering starts at 1."""
        if self.exponential:
            computed = self.base_delay * (2.0 ** max(0, attempt - 1))
        else:
            computed = self.base_delay
        if self.max_delay > 0:
            computed = min(computed, self.max_delay)
        return max(computed, floor_ms / 1000.0)


def parse_retry_after_ms(value: str | None) -> int | None:
    """Parse a Retry-After hint: seconds or an HTTP date; return None if unparseable."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return int(float(text) * 1000)
    except ValueError:
        pass
    try:
        deadline = parsedate_to_datetime(text)
    except TypeError, ValueError:
        return None
    if deadline is None:
        return None
    from datetime import datetime

    now = datetime.now(UTC)
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=UTC)
    return max(0, int((deadline - now).total_seconds() * 1000))


async def execute_with_retry[T](
    policy: RetryPolicy | None,
    operation: Callable[[], Awaitable[T]],
    *,
    is_retryable: Callable[[BaseException], bool],
    retry_after_ms_of: Callable[[BaseException], int | None] | None = None,
    is_rate_limited: Callable[[BaseException], bool] | None = None,
    on_retry: Callable[[RetryAttempt], None] | None = None,
    reason_of: Callable[[BaseException], str] | None = None,
) -> T:
    """Run the async operation per the policy; with no policy, run once.

    A rate-limited failure (per ``is_rate_limited``) may retry beyond
    ``max_retries`` until the cumulative scheduled wait reaches the policy's
    rate-limit span, so a per-minute quota window is actually spanned before
    giving up.
    """
    if policy is None:
        return await operation()
    attempt = 0
    rate_limited_waited = 0.0
    while True:
        try:
            return await operation()
        except Exception as exc:
            if not is_retryable(exc):
                raise
            limited = is_rate_limited(exc) if is_rate_limited is not None else False
            span_open = limited and rate_limited_waited < policy.rate_limit_span_seconds
            if attempt >= policy.max_retries and not span_open:
                raise
            attempt += 1
            floor = retry_after_ms_of(exc) if retry_after_ms_of is not None else None
            delay = policy.delay_for_attempt(attempt, floor or 0)
            if limited:
                rate_limited_waited += delay
            if on_retry is not None:
                reason = reason_of(exc) if reason_of is not None else str(exc)
                on_retry(
                    RetryAttempt(attempt, policy.max_retries, int(delay * 1000), reason)
                )
            await asyncio.sleep(delay)
