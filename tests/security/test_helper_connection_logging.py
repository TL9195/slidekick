"""LOG03: Helper connectivity monitoring tests."""

import json
import logging
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from slidekick.helper_connection_monitor import check_helper_connection


def test_helper_connection_success_generates_no_security_event(caplog):
    response = MagicMock()
    response.status = 200

    context = MagicMock()
    context.__enter__.return_value = response

    with (
        patch(
            "slidekick.helper_connection_monitor.urlopen",
            return_value=context,
        ),
        caplog.at_level(logging.DEBUG),
    ):
        result = check_helper_connection()

    assert result is True

    assert not any(record.name == "slidekick.security" for record in caplog.records)


def test_helper_connection_failure_generates_structured_event(caplog):
    secret = "SYNTHETIC_SECRET_DO_NOT_LOG"
    malicious_message = secret + "\nFORGED_SECURITY_EVENT"

    with (
        patch(
            "slidekick.helper_connection_monitor.urlopen",
            side_effect=URLError(malicious_message),
        ),
        caplog.at_level(logging.DEBUG),
    ):
        result = check_helper_connection()

    assert result is False

    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "slidekick.security"
    ]

    matching = [
        event for event in events if event["event_type"] == "helper_connection_failed"
    ]

    assert len(matching) == 1

    event = matching[0]

    assert event["component"] == "helper_connection_monitor"
    assert event["severity"] == "ERROR"
    assert event["outcome"] == "failed"
    assert isinstance(event["timestamp_utc"], str)

    assert secret not in caplog.text
    assert "FORGED_SECURITY_EVENT" not in caplog.text
