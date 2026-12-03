from collections import deque
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from slidekick.gesture_command_controller import GestureCommandController
from slidekick.presentation_adapter import PresentationAdapter
from slidekick.recognition import camera as camera_module
from slidekick.recognition.camera import emit_event, process_hand_detection
from slidekick.recognition.events import create_gesture_event
from slidekick.recognition.swipe_recognizer import (
    GestureCalibration,
    GestureRecognitionState,
)


class FakeAdapter(PresentationAdapter):
    def __init__(self):
        self.calls = []

    def next_slide(self) -> bool:
        self.calls.append("next")
        return True

    def previous_slide(self) -> bool:
        self.calls.append("previous")
        return True

    def pause_presentation(self) -> bool:
        self.calls.append("pause")
        return True

    def resume_presentation(self) -> bool:
        self.calls.append("resume")
        return True

    def end_presentation(self) -> bool:
        self.calls.append("end")
        return True


def test_camera_forwards_custom_calibration_to_recognizer():
    # Create custom calibration settings.
    calibration = GestureCalibration(
        min_displacement=0.30,
        ideal_displacement=0.40,
        confidence_threshold=0.80,
    )

    # Create mock MediaPipe hand detection results.
    hand_landmarks = [MagicMock(x=0.50, y=0.50, z=0.0) for _ in range(21)]

    result = MagicMock()
    result.hand_landmarks = [hand_landmarks]

    # Create a blank camera frame for landmark drawing.
    frame = np.zeros((480, 640, 3), dtype=np.uint8)

    position_history = deque(maxlen=45)
    gesture_state = GestureRecognitionState()

    # Mock swipe detection to inspect the calibration forwarded to it.
    with patch("slidekick.recognition.camera.detect_swipe") as mock_detect:
        mock_detect.return_value = None

        process_hand_detection(
            result=result,
            frame=frame,
            position_history=position_history,
            gesture_state=gesture_state,
            missed_hand_frames=0,
            calibration=calibration,
        )

        # Verify that the same custom calibration reaches detect_swipe.
        assert mock_detect.call_args.kwargs["calibration"] is calibration


def test_gesture_event_reaches_controller_and_adapter():
    adapter = FakeAdapter()
    controller = GestureCommandController(adapter=adapter)

    gesture_event = create_gesture_event(
        "swipe_right",
        0.85,
        100.0,
    )

    emit_event(gesture_event, controller.handle_event)

    assert adapter.calls == ["next"]


def test_gesture_event_reaches_event_handler():
    received_events = []

    gesture_event = create_gesture_event("swipe_right", 0.85, 100.0)

    emit_event(gesture_event, received_events.append)

    assert len(received_events) == 1
    assert received_events[0] == gesture_event
    assert received_events[0]["gesture"] == "swipe_right"
    assert received_events[0]["confidence"] == 0.85


def test_none_event_is_not_sent_to_handler():
    received_events = []

    emit_event(None, received_events.append)

    assert received_events == []


def test_event_is_safe_when_no_handler_is_provided():
    gesture_event = create_gesture_event(
        "swipe_left",
        0.80,
        100.0,
    )

    emit_event(gesture_event, None)


@pytest.mark.parametrize("static_enabled", [True, False])
def test_camera_static_gesture_dispatch_respects_configuration(
    static_enabled,
    monkeypatch,
):
    """Accepted static gestures are dispatched only when enabled."""

    # Simulate a stationary hand with 21 MediaPipe landmarks.
    hand_landmarks = [SimpleNamespace(x=0.5, y=0.5, z=0.0) for _ in range(21)]

    # Simulate MediaPipe consistently recognizing a valid pinch.
    recognition_result = SimpleNamespace(
        hand_landmarks=[hand_landmarks],
        gestures=[
            [
                SimpleNamespace(
                    category_name="pinch",
                    score=0.90,
                )
            ]
        ],
    )

    # Simulate four camera frames spanning 700 ms.
    # This is enough to satisfy the 400 ms static hold.
    frame_times = [100.0, 100.2, 100.5, 100.7]

    clock = {"time": 100.0, "frames": 0}

    fake_camera = MagicMock()
    fake_camera.isOpened.return_value = True

    def read_frame():
        frame_index = clock["frames"]
        clock["time"] = frame_times[frame_index]
        clock["frames"] += 1

        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        return True, frame

    fake_camera.read.side_effect = read_frame

    # Mock the MediaPipe recognizer, not SlideKick's
    # classification or arbitration logic.
    fake_recognizer = MagicMock()
    fake_recognizer.recognize_for_video.return_value = recognition_result

    recognizer_context = MagicMock()
    recognizer_context.__enter__.return_value = fake_recognizer

    # Prevent access to a real webcam.
    monkeypatch.setattr(
        camera_module,
        "open_camera",
        lambda index: fake_camera,
    )

    # Avoid loading MediaPipe's native image library in headless CI.
    # Keep the real camera loop, classification, and arbitration.
    monkeypatch.setattr(
        camera_module,
        "convert_frame_to_mediapipe",
        lambda frame: (frame, object()),
    )

    # Replace real MediaPipe inference with fixed predictions.
    monkeypatch.setattr(
        camera_module.mp.tasks.vision.GestureRecognizer,
        "create_from_options",
        lambda options: recognizer_context,
    )

    # Control elapsed time without waiting in real time.
    monkeypatch.setattr(
        camera_module.time,
        "monotonic",
        lambda: clock["time"],
    )

    received_events = []

    # Execute the actual SlideKick camera processing loop.
    camera_module.run_camera(
        event_handler=received_events.append,
        enable_static_events=static_enabled,
        should_stop=lambda: clock["frames"] >= len(frame_times),
        on_frame=lambda frame: None,
    )

    # Ignore landmark events; only inspect recognized gestures.
    gesture_events = [
        event for event in received_events if event["event_type"] == "gesture"
    ]

    pinch_events = [event for event in gesture_events if event["gesture"] == "pinch"]

    if static_enabled:
        assert len(pinch_events) == 1
        assert pinch_events[0]["confidence"] == pytest.approx(0.90)
    else:
        assert pinch_events == []

    # The camera must release resources after processing.
    fake_camera.release.assert_called_once()
