"""Verify the live recognizer uses the selected pre-trained model."""

import ctypes
import sys

import mediapipe as mp
import numpy as np
import pytest

from slidekick.config import ROOT
from slidekick.recognition.camera import create_recognizer_options
from slidekick.recognition.static_gesture_recognizer import get_static_gesture_candidate


@pytest.mark.parametrize(
    "model_name", ["custom_gesture.task", "gesture_recognizer.task"]
)
def test_camera_uses_selected_model_outside_repo(monkeypatch, tmp_path, model_name):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SLIDEKICK_MODEL_PATH", f"models/{model_name}")

    options = create_recognizer_options()

    expected_model = ROOT / "models" / model_name
    assert options.base_options.model_asset_path == str(expected_model)
    assert expected_model.is_file()


def test_custom_model_processes_a_video_frame_outside_repo(monkeypatch, tmp_path):
    if sys.platform == "linux":
        try:
            ctypes.CDLL("libGLESv2.so.2")
        except OSError as exc:
            if (
                str(exc)
                != "libGLESv2.so.2: cannot open shared object file: No such file or directory"
            ):
                raise
            pytest.skip("MediaPipe video inference requires libGLESv2.so.2 on Linux")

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
