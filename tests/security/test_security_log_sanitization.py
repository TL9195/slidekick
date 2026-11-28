"""T05: Security log metadata must not contain untrusted values."""

import logging

import pytest

from slidekick.security_logging import log_security_event


@pytest.mark.parametrize(
    "field",
    ["event_type", "component", "outcome"],
)
def test_t05_rejects_untrusted_security_metadata(caplog, field):
    secret = "SYNTHETIC_SECRET_DO_NOT_LOG"
    malicious = secret + "\nFORGED_SECURITY_EVENT"

    event = {
        "event_type": "command_rejected",
        "component": "presentation_adapter",
        "severity": "WARNING",
        "outcome": "rejected",
    }

    event[field] = malicious

    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError):
        log_security_event(**event)

    assert secret not in caplog.text
    assert "FORGED_SECURITY_EVENT" not in caplog.text
