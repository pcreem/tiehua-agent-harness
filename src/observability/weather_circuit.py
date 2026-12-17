"""Circuit breaker for weather API providers."""

import time
from typing import Dict, Optional
from enum import Enum


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Circuit breaker that tracks failures per provider."""

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: int = 300):
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._failures: Dict[str, int] = {}
        self._state: Dict[str, CircuitState] = {}
        self._opened_at: Dict[str, float] = {}

    def can_call(self, provider: str) -> bool:
        """Return True if provider can be called."""
        state = self._state.get(provider, CircuitState.CLOSED)
        if state == CircuitState.CLOSED:
            return True
        if state == CircuitState.OPEN:
            opened = self._opened_at.get(provider, 0)
            if time.time() - opened >= self.cooldown_seconds:
                self._state[provider] = CircuitState.HALF_OPEN
                return True
            return False
        # HALF_OPEN: allow one trial call
        return True

    def record_success(self, provider: str) -> None:
        """Record successful call, reset circuit."""
        self._failures[provider] = 0
        self._state[provider] = CircuitState.CLOSED
        self._opened_at.pop(provider, None)

    def record_failure(self, provider: str) -> None:
        """Record failed call, potentially open circuit."""
        failures = self._failures.get(provider, 0) + 1
        self._failures[provider] = failures
        if failures >= self.failure_threshold:
            self._state[provider] = CircuitState.OPEN
            self._opened_at[provider] = time.time()

    def get_state(self, provider: str) -> CircuitState:
        return self._state.get(provider, CircuitState.CLOSED)
