"""Monitor connectivity to the native SlideKick helper."""

from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from .security_logging import log_security_event

HELPER_HEALTH_URL = "http://127.0.0.1:8000/health"


def check_helper_connection(
    url: str = HELPER_HEALTH_URL,
    timeout: float = 2.0,
) -> bool:
    """Check helper reachability and report connection failures."""

    try:
        with urlopen(url, timeout=timeout) as response:
            if response.status == 200:
                return True

    except (HTTPError, URLError, OSError, TimeoutError):
        pass

    log_security_event(
        event_type="helper_connection_failed",
        component="helper_connection_monitor",
        severity="ERROR",
        outcome="failed",
    )

    return False
