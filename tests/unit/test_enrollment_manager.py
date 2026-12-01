import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from slidekick.enrollment_manager import EnrollmentManager
from slidekick.gesture_enrollment import EnrollmentSession


def _make_jpeg_base64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), color=(30, 144, 255)).save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_manager_isolates_sessions_and_completes_manifest(tmp_path: Path) -> None:
    manager = EnrollmentManager(tmp_path / "enrollments")
    img_b64 = _make_jpeg_base64()

    manager.create_session("profile_a", "enroll_01", "peace_sign", target_per_stage=1)
    manager.create_session("profile_b", "enroll_02", "thumbs_up", target_per_stage=1)

    for idx, stage in enumerate(EnrollmentSession.STAGES):
        manager.submit_sample("enroll_01", img_b64, stage, f"grp_a_{idx}")
        manager.submit_sample("enroll_02", img_b64, stage, f"grp_b_{idx}")

    status_a = manager.get_session_status("enroll_01")
    status_b = manager.get_session_status("enroll_02")
    assert status_a["total_samples"] == 8
    assert status_b["total_samples"] == 8
    assert status_a["session_dir"] != status_b["session_dir"]

    done_a = manager.complete_enrollment("enroll_01")
    assert done_a["status"] == "success"
    assert Path(done_a["manifest_file"]).exists()


def test_manager_rejects_incomplete_completion_and_supports_cancellation(
    tmp_path: Path,
) -> None:
    manager = EnrollmentManager(tmp_path / "enrollments")
    manager.create_session(
        "profile_a", "enroll_partial", "peace_sign", target_per_stage=1
    )
    manager.submit_sample("enroll_partial", _make_jpeg_base64(), "neutral", "grp_0")

    with pytest.raises(ValueError, match="incomplete"):
        manager.complete_enrollment("enroll_partial")

    session_dir = Path(manager.get_session_status("enroll_partial")["session_dir"])
    assert session_dir.exists()

    cancelled = manager.cancel_enrollment("enroll_partial")
    assert cancelled["status"] == "cancelled"
    assert not session_dir.exists()

    with pytest.raises(ValueError, match="cancelled"):
        manager.submit_sample("enroll_partial", _make_jpeg_base64(), "neutral", "grp_1")


def test_manager_rejects_duplicate_and_unsafe_ids(tmp_path: Path) -> None:
    manager = EnrollmentManager(tmp_path / "enrollments")
    manager.create_session("profile_a", "enroll_dup", "peace_sign", target_per_stage=1)

    with pytest.raises(ValueError, match="already exists"):
        manager.create_session(
            "profile_a", "enroll_dup", "peace_sign", target_per_stage=1
        )

    with pytest.raises(ValueError, match="Invalid enrollment_id"):
        manager.get_session_status("../escape")
