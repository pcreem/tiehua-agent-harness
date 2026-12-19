"""Retry Policy - Shared retry configuration for tools and LLM."""

from dataclasses import dataclass


@dataclass
class RetryPolicy:
    """Unified retry policy for LLM synthesis and tool retries."""

    max_attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 10.0
    max_total_time: float = 30.0

    def delay_for(self, attempt: int) -> float:
        return min(self.base_delay * (2 ** attempt), self.max_delay)