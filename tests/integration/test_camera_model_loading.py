"""Verify the live recognizer uses the selected pre-trained model."""

import mediapipe as mp
import numpy as np

from slidekick.config import ROOT
from slidekick.recognition.camera import create_recognizer_options
from slidekick.recognition.static_gesture_recognizer import get_static_gesture_candidate


def test_camera_honors_model_override(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SLIDEKICK_MODEL_PATH", "models/gesture_recognizer.task")

    options = create_recognizer_options()

    assert options.base_options.model_asset_path == str(
        ROOT / "models" / "gesture_recognizer.task"
    )


def test_custom_model_processes_a_video_frame_outside_repo(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SLIDEKICK_MODEL_PATH", "models/custom_gesture.task")
    frame = mp.Image(
        image_format=mp.ImageFormat.SRGB,
        data=np.zeros((128, 128, 3), dtype=np.uint8),
    )

    with mp.tasks.vision.GestureRecognizer.create_from_options(
        create_recognizer_options()
    ) as recognizer:
        result = recognizer.recognize_for_video(frame, 0)

    assert get_static_gesture_candidate(result) is None
