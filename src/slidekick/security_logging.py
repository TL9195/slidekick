"""Centralized structured logging for SlideKick security events."""

import json
import logging
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Lock

logger = logging.getLogger("slidekick.security")

VALID_SEVERITIES = {
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}

VALID_EVENT_TYPES = frozenset(
    {
        "command_rejected",
        "native_execution_failed",
        "malformed_event",
        "repeated_security_failure",
        "helper_connection_failed",
    }
)

VALID_COMPONENTS = frozenset(
    {
        "presentation_adapter",
        "windows_helper",
        "session_coordinator",
        "security_logging",
        "helper_connection_monitor",
    }
)

VALID_OUTCOMES = frozenset(
    {
        "rejected",
        "failed",
        "detected",
    }
)


class RepeatedFailureDetector:
    """Detect repeated matching failures within a rolling time window."""

    def __init__(
        self,
        threshold: int = 3,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if threshold < 1:
            raise ValueError("Threshold must be positive")

        if window_seconds <= 0:
            raise ValueError("Window must be positive")

        self.threshold = threshold
        self.window_seconds = window_seconds
        self.clock = clock

        self._failures: dict[tuple[str, str], deque[float]] = {}
        self._alerted: set[tuple[str, str]] = set()
        self._lock = Lock()

    def record_failure(
        self,
        event_type: str,
        component: str,
    ) -> bool:
        """Return True only when a new anomaly threshold is reached."""

        now = self.clock()
        key = (event_type, component)

        with self._lock:
            timestamps = self._failures.setdefault(key, deque())

            # Remove failures outside the rolling time window.
            while timestamps and now - timestamps[0] >= self.window_seconds:
                timestamps.popleft()

            # A previous anomaly has ended when fewer than
            # threshold failures remain in the active window.
            if len(timestamps) < self.threshold:
                self._alerted.discard(key)

            timestamps.append(now)

            if len(timestamps) >= self.threshold and key not in self._alerted:
                self._alerted.add(key)
                return True

            return False


FAILURE_EVENT_TYPES = frozenset(
    {
        "command_rejected",
        "native_execution_failed",
        "malformed_event",
        "helper_connection_failed",
    }
)

failure_detector = RepeatedFailureDetector()


def log_security_event(
    event_type: str,
    component: str,
    severity: str,
    outcome: str,
) -> None:
    """Emit a structured security event using trusted metadata."""

    if severity not in VALID_SEVERITIES:
        raise ValueError("Unsupported security severity")

    if event_type not in VALID_EVENT_TYPES:
        raise ValueError("Unsupported security event type")

    if component not in VALID_COMPONENTS:
        raise ValueError("Unsupported security component")

    if outcome not in VALID_OUTCOMES:
        raise ValueError("Unsupported security outcome")

    event = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "event_type": event_type,
        "component": component,
        "severity": severity,
        "outcome": outcome,
    }

    logger.log(
        VALID_SEVERITIES[severity],
        json.dumps(event),
    )

    if event_type in FAILURE_EVENT_TYPES and failure_detector.record_failure(
        event_type, component
    ):
        log_security_event(
            event_type="repeated_security_failure",
            component="security_logging",
            severity="WARNING",
            outcome="detected",
        )
