"""PERF-N01: fast or failing input must not send extra or stuck commands."""

import pytest
from _pipeline import FPS, FakeClock, Pipeline, RecordingAdapter

from slidekick.recognition import camera
from slidekick.recognition.swipe_recognizer import SWIPE_COOLDOWN

RIGHT = [0.30 + 0.03 * i for i in range(12)]
LEFT = list(reversed(RIGHT))


@pytest.fixture
def clock(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(camera, "time", clock)
    return clock


def test_hand_waving_back_and_forth_sends_one_command(clock):
    adapter = RecordingAdapter()
    pipeline = Pipeline(clock, adapter)

    # Right, back left, right again: 36 frames at 30 fps, inside the cooldown.
    for x in RIGHT + LEFT + RIGHT:
        pipeline.feed(x)

    assert adapter.commands() == ["next"]


def test_high_frame_rate_swipe_sends_one_command(clock):
    adapter = RecordingAdapter()
    pipeline = Pipeline(clock, adapter)

    # Same distance as RIGHT, sampled at 120 fps.
    for i in range(48):
        pipeline.feed(0.30 + 0.0075 * i, fps=120)

    assert adapter.commands() == ["next"]


def test_swipe_after_cooldown_is_accepted(clock):
    adapter = RecordingAdapter()
    pipeline = Pipeline(clock, adapter)

    # Complete the cooldown while the hand is stationary.
    stationary_frames = int((SWIPE_COOLDOWN + 0.5) * FPS)

    for x in RIGHT + LEFT:
        pipeline.feed(x)

    for _ in range(stationary_frames):
        pipeline.feed(LEFT[0])

    for x in LEFT:
        pipeline.feed(x)

    assert adapter.commands() == ["next", "previous"]


class FailOnceAdapter(RecordingAdapter):
    def __init__(self):
        super().__init__()
        self.failed = False

    def next_slide(self) -> bool:
        if not self.failed:
            self.failed = True
            raise RuntimeError("adapter failed")
        return super().next_slide()


def test_adapter_failure_is_raised_and_next_swipe_still_works(clock):
    adapter = FailOnceAdapter()
    pipeline = Pipeline(clock, adapter)

    # Raised, not swallowed. Note run_camera doesn't catch it, so the real app exits.
    with pytest.raises(RuntimeError, match="adapter failed"):
        pipeline.run_swipe(RIGHT)

    pipeline.run_swipe(RIGHT)

    assert adapter.commands() == ["next"]


class RejectingAdapter(RecordingAdapter):
    def next_slide(self) -> bool:
        self._record("next")
        return False


def test_rejected_command_does_not_block_later_commands(clock):
    adapter = RejectingAdapter()
    pipeline = Pipeline(clock, adapter)

    pipeline.run_swipe(RIGHT)
    pipeline.run_swipe(LEFT)

    assert adapter.commands() == ["next", "previous"]


@pytest.mark.parametrize("fps", [15, 30, 60, 90, 120])
@pytest.mark.parametrize(
    ("direction", "expected"),
    [(1, "next"), (-1, "previous")],
)
def test_swipe_is_recognized_across_frame_rates(clock, fps, direction, expected):
    adapter = RecordingAdapter()
    pipeline = Pipeline(clock, adapter)

    start = 0.30 if direction == 1 else 0.70
    velocity = 0.9
    duration = 0.4

    for i in range(int(duration * fps) + 1):
        x = start + direction * velocity * i / fps
        pipeline.feed(x, fps=fps)

    assert adapter.commands() == [expected]


@pytest.mark.parametrize("fps", [15, 30, 60, 90, 120])
def test_stationary_hand_sends_no_command_across_frame_rates(clock, fps):
    adapter = RecordingAdapter()
    pipeline = Pipeline(clock, adapter)

    for _ in range(fps * 2):
        pipeline.feed(0.50, fps=fps)

    assert adapter.commands() == []


@pytest.mark.parametrize("fps", [15, 30, 60, 90, 120])
def test_continuous_motion_does_not_duplicate_commands(clock, fps):
    adapter = RecordingAdapter()
    pipeline = Pipeline(clock, adapter)

    positions = [0.30 + 0.9 * i / fps for i in range(int(0.4 * fps) + 1)]

    for x in positions + list(reversed(positions)) + positions:
        pipeline.feed(x, fps=fps)

    assert adapter.commands() == ["next"]


@pytest.mark.parametrize("fps", [15, 30, 60, 90, 120])
@pytest.mark.parametrize(
    ("direction", "expected"),
    [(1, "next"), (-1, "previous")],
)
def test_strict_calibration_swipe_across_frame_rates(
    clock, monkeypatch, fps, direction, expected
):
    from slidekick.recognition.swipe_recognizer import GestureCalibration

    calibration = GestureCalibration(
        min_displacement=0.18,
        confidence_threshold=0.90,
    )

    original_detect = camera.detect_swipe

    def calibrated_detect(*args, **kwargs):
        kwargs["calibration"] = calibration
        return original_detect(*args, **kwargs)

    monkeypatch.setattr(camera, "detect_swipe", calibrated_detect)

    adapter = RecordingAdapter()
    pipeline = Pipeline(clock, adapter)

    start = 0.25 if direction == 1 else 0.75

    for i in range(int(0.8 * fps) + 1):
        pipeline.feed(
            start + direction * 0.5 * i / fps,
            fps=fps,
        )

    assert adapter.commands() == [expected]


@pytest.mark.parametrize("fps", [15, 30, 60, 90, 120])
def test_position_history_respects_calibration_duration(clock, monkeypatch, fps):
    from slidekick.recognition.swipe_recognizer import GestureCalibration

    calibration = GestureCalibration()
    original_detect = camera.detect_swipe

    def calibrated_detect(*args, **kwargs):
        kwargs["calibration"] = calibration
        return original_detect(*args, **kwargs)

    monkeypatch.setattr(camera, "detect_swipe", calibrated_detect)

    adapter = RecordingAdapter()
    pipeline = Pipeline(clock, adapter)

    for i in range(fps * 4):
        x = 0.45 if i % 2 == 0 else 0.50
        pipeline.feed(x, fps=fps)

        history = pipeline.position_history

        if len(history) > 1:
            duration = history[-1][0] - history[0][0]
            assert duration <= calibration.max_swipe_duration + 1e-9

        assert len(history) <= camera.POSITION_HISTORY_SIZE

    assert adapter.commands() == []
    assert len(pipeline.position_history) > 1
