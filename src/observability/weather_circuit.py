"""Circuit breaker for weather API providers."""

import time
import threading
from typing import Dict, Optional
from enum import Enum


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Circuit breaker that tracks failures per provider.

    HALF_OPEN state allows exactly one trial call. After the trial call
    completes (success or failure), the circuit transitions to CLOSED or OPEN
    respectively, preventing multiple concurrent requests from slipping through
    during the half-open probe.
    """

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: int = 300):
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._lock = threading.Lock()
        self._failures: Dict[str, int] = {}
        self._state: Dict[str, CircuitState] = {}
        self._opened_at: Dict[str, float] = {}
        self._half_open_tested: Dict[str, bool] = {}

    def can_call(self, provider: str) -> bool:
        """Return True if provider can be called.

        In HALF_OPEN state, only one trial call is allowed; subsequent calls
        return False until the result is recorded via record_success/failure.
        """
        with self._lock:
            state = self._state.get(provider, CircuitState.CLOSED)
            if state == CircuitState.CLOSED:
                return True
            if state == CircuitState.OPEN:
                opened = self._opened_at.get(provider, 0)
                if time.time() - opened >= self.cooldown_seconds:
                    self._state[provider] = CircuitState.HALF_OPEN
                    self._half_open_tested[provider] = False
                    return True
                return False
            # HALF_OPEN: allow exactly one trial call
            if not self._half_open_tested.get(provider, False):
                self._half_open_tested[provider] = True
                return True
            return False

    def record_success(self, provider: str) -> None:
        """Record successful call, reset circuit."""
        with self._lock:
            self._failures[provider] = 0
            self._state[provider] = CircuitState.CLOSED
            self._opened_at.pop(provider, None)
            self._half_open_tested.pop(provider, None)

    def record_failure(self, provider: str) -> None:
        """Record failed call, potentially open circuit."""
        with self._lock:
            failures = self._failures.get(provider, 0) + 1
            self._failures[provider] = failures
            self._half_open_tested.pop(provider, None)
            if failures >= self.failure_threshold:
                self._state[provider] = CircuitState.OPEN
                self._opened_at[provider] = time.time()
            else:
                # Still in HALF_OPEN but failed the probe -> go back to OPEN
                if self._state.get(provider) == CircuitState.HALF_OPEN:
                    self._state[provider] = CircuitState.OPEN
                    self._opened_at[provider] = time.time()

    def get_state(self, provider: str) -> CircuitState:
        with self._lock:
            return self._state.get(provider, CircuitState.CLOSED)

    def reset(self, provider: Optional[str] = None) -> None:
        """Reset circuit state for a provider, or all providers if None."""
        with self._lock:
            if provider is None:
                self._failures.clear()
                self._state.clear()
                self._opened_at.clear()
                self._half_open_tested.clear()
            else:
                self._failures.pop(provider, None)
                self._state.pop(provider, None)
                self._opened_at.pop(provider, None)
                self._half_open_tested.pop(provider, None)
