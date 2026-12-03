"""Monitor connectivity to the native SlideKick helper."""

from http.client import HTTPConnection, HTTPException

from .security_logging import log_security_event

HELPER_HEALTH_URL = "http://127.0.0.1:8000/health"


def check_helper_connection(
    url: str = HELPER_HEALTH_URL,
    timeout: float = 2.0,
) -> bool:
    """Check helper reachability and report connection failures."""

    connection = None

    try:
        # Only the known local helper endpoint is permitted.
        if url != HELPER_HEALTH_URL:
            raise ValueError("Unsupported helper health endpoint")

        connection = HTTPConnection(
            host="127.0.0.1",
            port=8000,
            timeout=timeout,
        )

        connection.request("GET", "/health")
        response = connection.getresponse()

        if response.status == 200:
            return True

    except (ValueError, HTTPException, OSError, TimeoutError):
        pass

    finally:
        if connection is not None:
            connection.close()

    log_security_event(
        event_type="helper_connection_failed",
        component="helper_connection_monitor",
        severity="ERROR",
        outcome="failed",
    )

    return False
