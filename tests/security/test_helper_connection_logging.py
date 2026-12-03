"""LOG03: Helper connectivity monitoring tests."""

import json
import logging
from unittest.mock import patch

from slidekick.helper_connection_monitor import check_helper_connection


def test_helper_connection_success_generates_no_security_event(caplog):
    with (
        patch("slidekick.helper_connection_monitor.HTTPConnection") as connection_class,
        caplog.at_level(logging.DEBUG),
    ):
        connection = connection_class.return_value
        connection.getresponse.return_value.status = 200

        result = check_helper_connection()

    assert result is True
    connection.request.assert_called_once_with("GET", "/health")
    connection.close.assert_called_once()

    assert not any(record.name == "slidekick.security" for record in caplog.records)


def test_helper_connection_failure_generates_structured_event(caplog):
    secret = "SYNTHETIC_SECRET_DO_NOT_LOG"
    malicious_message = secret + "\nFORGED_SECURITY_EVENT"

    with (
        patch("slidekick.helper_connection_monitor.HTTPConnection") as connection_class,
        caplog.at_level(logging.DEBUG),
    ):
        connection = connection_class.return_value
        connection.request.side_effect = OSError(malicious_message)

        result = check_helper_connection()

    assert result is False
    connection.close.assert_called_once()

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


def test_helper_connection_rejects_untrusted_url(caplog):
    with (
        patch("slidekick.helper_connection_monitor.HTTPConnection") as connection_class,
        caplog.at_level(logging.DEBUG),
    ):
        result = check_helper_connection("file:///etc/passwd")

    assert result is False
    connection_class.assert_not_called()

    assert any(record.name == "slidekick.security" for record in caplog.records)
