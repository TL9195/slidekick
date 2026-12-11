"""Verify live calibration changes through the recognition pipeline."""

from collections import deque
from types import SimpleNamespace

import numpy as np
import pytest

from slidekick.api_server import Backend, create_app
from slidekick.gesture_command_controller import GestureCommandController
from slidekick.recognition import camera
from slidekick.recognition.swipe_recognizer import GestureRecognitionState
from slidekick.session_coordinator import SessionCoordinator

DEFAULT_CALIBRATION = {
    "min_displacement": 0.10,
    "max_swipe_duration": 1.75,
    "confidence_threshold": 0.55,
    "swipe_cooldown": 1.5,
}


class RecordingAdapter:
    def __init__(self):
        self.calls = []

    def next_slide(self):
        self.calls.append("next")
        return True

    def previous_slide(self):
        self.calls.append("previous")
        return True


class LivePipeline:
    def __init__(self, tmp_path, monkeypatch):
        self.adapter = RecordingAdapter()

        coordinator = SessionCoordinator(
            gestures=GestureCommandController(self.adapter)
        )

        self.backend = Backend(
            coordinator,
            calibration_path=tmp_path / "calibration.json",
        )

        self.client = create_app(self.backend).test_client()

        self.now = 100.0
        self.history = deque(maxlen=camera.POSITION_HISTORY_SIZE)
        self.state = GestureRecognitionState()
        self.frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.missed = 0

        monkeypatch.setattr(
            camera,
            "time",
            SimpleNamespace(monotonic=lambda: self.now),
        )

        response = self.client.post(
            "/api/session/start",
            json={},
        )

        assert response.status_code == 200
        self.backend.camera_ready()

    def update(self, **changes):
        return self.client.put(
            "/api/calibration",
            json={**DEFAULT_CALIBRATION, **changes},
        )

    def feed(self, x, elapsed=0.10):
        self.now += elapsed

        landmarks = [SimpleNamespace(x=x, y=0.50, z=0.0) for _ in range(21)]

        result = SimpleNamespace(hand_landmarks=[landmarks])

        event, landmark_event, self.missed = camera.process_hand_detection(
            result,
            self.frame,
            self.history,
            self.state,
            self.missed,
            calibration=self.backend.calibration,
        )

        camera.emit_event(event, self.backend.handle_event)
        camera.emit_event(
            landmark_event,
            self.backend.handle_event,
        )

    def swipe(self):
        for x in [0.30, 0.34, 0.38, 0.42, 0.45]:
            self.feed(x)

    def settle(self):
        for _ in range(30):
            self.feed(0.30)


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    return LivePipeline(tmp_path, monkeypatch)


def test_default_calibration_recognizes_swipe(pipeline):
    pipeline.swipe()

    assert pipeline.adapter.calls == ["next"]


def test_live_confidence_update_changes_recognition(pipeline):
    pipeline.swipe()
    assert pipeline.adapter.calls == ["next"]

    pipeline.settle()

    response = pipeline.update(confidence_threshold=0.95)
    assert response.status_code == 200

    pipeline.swipe()

    assert pipeline.adapter.calls == ["next"]


def test_live_displacement_update_rejects_short_swipe(pipeline):
    response = pipeline.update(min_displacement=0.18)
    assert response.status_code == 200

    pipeline.swipe()

    assert pipeline.adapter.calls == []


def test_restoring_defaults_recovers_recognition(pipeline):
    assert pipeline.update(confidence_threshold=0.95).status_code == 200

    pipeline.swipe()
    assert pipeline.adapter.calls == []

    pipeline.settle()

    assert pipeline.update().status_code == 200

    pipeline.swipe()

    assert pipeline.adapter.calls == ["next"]


def test_invalid_update_preserves_recognition_behavior(pipeline):
    original = pipeline.backend.calibration

    response = pipeline.update(min_displacement=-0.1)

    assert response.status_code == 400
    assert pipeline.backend.calibration == original

    pipeline.swipe()

    assert pipeline.adapter.calls == ["next"]


def test_live_cooldown_update_allows_earlier_rearming(pipeline):
    pipeline.swipe()
    assert pipeline.adapter.calls == ["next"]

    response = pipeline.update(swipe_cooldown=0.20)
    assert response.status_code == 200

    for _ in range(6):
        pipeline.feed(0.30)

    pipeline.swipe()

    assert pipeline.adapter.calls == ["next", "next"]
