"""T06: Normal application behavior must not produce security incidents."""

import logging

from slidekick.gesture_command_controller import GestureCommandController
from slidekick.presentation_adapter import KeyboardPresentationAdapter
from slidekick.session_coordinator import SessionCoordinator


def test_t06_valid_presentation_command_generates_no_security_warning(
    caplog,
    fake_pyautogui,
):
    adapter = KeyboardPresentationAdapter()

    with caplog.at_level(logging.WARNING):
        result = adapter.execute_command("next")

    assert result["status"] == "success"
    fake_pyautogui.press.assert_called_once_with("right")
    assert not any(record.name == "slidekick.security" for record in caplog.records)


def test_t06_unbound_gesture_generates_no_security_warning(caplog):
    coordinator = SessionCoordinator(gestures=GestureCommandController())
    coordinator.start()

    with caplog.at_level(logging.WARNING):
        result = coordinator.handle_event(
            {
                "event_type": "gesture",
                "gesture": "unknown_gesture",
            }
        )

    assert result is False
    assert not any(record.name == "slidekick.security" for record in caplog.records)


def test_t06_paused_session_generates_no_security_warning(caplog):
    coordinator = SessionCoordinator()
    coordinator.start()
    coordinator.pause()

    with caplog.at_level(logging.WARNING):
        result = coordinator.handle_event(
            {
                "event_type": "gesture",
                "gesture": "swipe_right",
            }
        )

    assert result is False
    assert not any(record.name == "slidekick.security" for record in caplog.records)


def test_t06_landmark_event_generates_no_security_warning(caplog):
    coordinator = SessionCoordinator()
    coordinator.start()

    with caplog.at_level(logging.WARNING):
        result = coordinator.handle_event(
            {
                "event_type": "landmarks",
                "landmarks": [],
            }
        )

    assert result is False
    assert not any(record.name == "slidekick.security" for record in caplog.records)
