"""T04: Deterministic repeated security-failure detection tests."""

from slidekick.security_logging import RepeatedFailureDetector


def test_t04_three_matching_failures_trigger_one_alert():
    current_time = [100.0]

    detector = RepeatedFailureDetector(
        threshold=3,
        window_seconds=60,
        clock=lambda: current_time[0],
    )

    assert detector.record_failure("command_rejected", "presentation_adapter") is False

    current_time[0] = 110.0
    assert detector.record_failure("command_rejected", "presentation_adapter") is False

    current_time[0] = 120.0
    assert detector.record_failure("command_rejected", "presentation_adapter") is True

    current_time[0] = 130.0
    assert detector.record_failure("command_rejected", "presentation_adapter") is False


def test_t04_different_failures_are_counted_separately():
    detector = RepeatedFailureDetector(clock=lambda: 100.0)

    assert detector.record_failure("command_rejected", "presentation_adapter") is False
    assert detector.record_failure("malformed_event", "session_coordinator") is False
    assert detector.record_failure("command_rejected", "presentation_adapter") is False

    assert detector.record_failure("malformed_event", "session_coordinator") is False
    assert detector.record_failure("command_rejected", "presentation_adapter") is True

    assert detector.record_failure("malformed_event", "session_coordinator") is True


def test_t04_expired_failures_do_not_count():
    current_time = [100.0]
    detector = RepeatedFailureDetector(clock=lambda: current_time[0])

    assert detector.record_failure("command_rejected", "presentation_adapter") is False

    current_time[0] = 120.0
    assert detector.record_failure("command_rejected", "presentation_adapter") is False

    # The previous failures are now outside the rolling window.
    current_time[0] = 181.0
    assert detector.record_failure("command_rejected", "presentation_adapter") is False

    current_time[0] = 182.0
    assert detector.record_failure("command_rejected", "presentation_adapter") is False

    current_time[0] = 183.0
    assert detector.record_failure("command_rejected", "presentation_adapter") is True


def test_t04_alert_can_rearm_after_window_expires():
    current_time = [100.0]
    detector = RepeatedFailureDetector(clock=lambda: current_time[0])

    for _ in range(2):
        assert (
            detector.record_failure("command_rejected", "presentation_adapter") is False
        )

    assert detector.record_failure("command_rejected", "presentation_adapter") is True

    # All previous events expire.
    current_time[0] = 161.0

    assert detector.record_failure("command_rejected", "presentation_adapter") is False
    assert detector.record_failure("command_rejected", "presentation_adapter") is False
    assert detector.record_failure("command_rejected", "presentation_adapter") is True


def test_t04_logger_emits_one_structured_anomaly(caplog, monkeypatch):
    """Three matching failures produce one structured anomaly event."""
    import json
    import logging

    from slidekick import security_logging

    current_time = [100.0]

    detector = RepeatedFailureDetector(
        clock=lambda: current_time[0],
    )

    monkeypatch.setattr(security_logging, "failure_detector", detector)

    with caplog.at_level(logging.WARNING, logger="slidekick.security"):
        for _ in range(4):
            security_logging.log_security_event(
                event_type="command_rejected",
                component="presentation_adapter",
                severity="WARNING",
                outcome="rejected",
            )

    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "slidekick.security"
    ]

    failures = [event for event in events if event["event_type"] == "command_rejected"]

    anomalies = [
        event for event in events if event["event_type"] == "repeated_security_failure"
    ]

    assert len(failures) == 4
    assert len(anomalies) == 1

    alert = anomalies[0]

    assert alert["component"] == "security_logging"
    assert alert["severity"] == "WARNING"
    assert alert["outcome"] == "detected"
    assert "timestamp_utc" in alert
