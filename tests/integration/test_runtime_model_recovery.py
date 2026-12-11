from unittest.mock import MagicMock

import pytest

from slidekick.config import ROOT
from slidekick.recognition import camera as camera_module


@pytest.fixture
def runtime(monkeypatch):
    monkeypatch.setenv("SLIDEKICK_MODEL_PATH", "models/selected.task")
    capture = MagicMock()
    capture.isOpened.return_value = True

    recognizer = MagicMock()
    factory = MagicMock(return_value=recognizer)
    executor = MagicMock()
    ready = MagicMock()

    monkeypatch.setattr(camera_module, "open_camera", lambda index: capture)
    monkeypatch.setattr(camera_module, "ThreadPoolExecutor", lambda **kwargs: executor)
    monkeypatch.setattr(
        camera_module.mp.tasks.vision.GestureRecognizer,
        "create_from_options",
        factory,
    )

    return capture, recognizer, factory, executor, ready


def run_session(ready):
    camera_module.run_camera(
        event_handler=MagicMock(),
        on_ready=ready,
        on_frame=lambda frame: None,
        should_stop=lambda: True,
    )


def loaded_paths(factory):
    return [
        call.args[0].base_options.model_asset_path for call in factory.call_args_list
    ]


def test_valid_custom_model_is_preferred(runtime):
    capture, _recognizer, factory, executor, ready = runtime

    run_session(ready)

    assert loaded_paths(factory) == [str(ROOT / "models" / "selected.task")]
    ready.assert_called_once()
    capture.release.assert_called_once()
    executor.shutdown.assert_called_once()


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError("Custom model missing"),
        RuntimeError("Custom model corrupted"),
    ],
    ids=["missing-custom", "corrupted-custom"],
)
def test_custom_model_failure_uses_default(runtime, failure):
    capture, recognizer, factory, executor, ready = runtime
    factory.side_effect = [failure, recognizer]

    run_session(ready)

    assert loaded_paths(factory) == [
        str(ROOT / "models" / "selected.task"),
        str(ROOT / "models" / "gesture_recognizer.task"),
    ]
    ready.assert_called_once()
    capture.release.assert_called_once()
    executor.shutdown.assert_called_once()


def test_both_models_fail_safely(runtime, capsys):
    capture, _recognizer, factory, executor, ready = runtime
    factory.side_effect = [
        FileNotFoundError("Custom model missing"),
        RuntimeError("Default model invalid"),
    ]

    run_session(ready)

    assert loaded_paths(factory) == [
        str(ROOT / "models" / "selected.task"),
        str(ROOT / "models" / "gesture_recognizer.task"),
    ]
    ready.assert_not_called()
    capture.release.assert_called_once()
    executor.shutdown.assert_called_once()
    assert "Could not initialize gesture recognizer" in capsys.readouterr().out


def test_model_failure_closes_preview_window(runtime, monkeypatch):
    capture, _recognizer, factory, executor, ready = runtime

    factory.side_effect = RuntimeError("Invalid model")

    close_windows = MagicMock()

    monkeypatch.setattr(camera_module, "create_camera_window", lambda: "Test Preview")
    monkeypatch.setattr(camera_module, "close_camera_windows", close_windows)

    camera_module.run_camera(
        event_handler=MagicMock(),
        on_ready=ready,
        should_stop=lambda: True,
    )

    ready.assert_not_called()
    capture.release.assert_called_once()
    executor.shutdown.assert_called_once()
    close_windows.assert_called_once()
