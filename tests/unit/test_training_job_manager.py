import threading
import time
from pathlib import Path

import pytest

from slidekick.recognition.training_runner import TrainingRunResult
from slidekick.training_job_client import TrainingJobClient
from slidekick.training_job_manager import TrainingJobManager


def test_background_job_transitions_to_ready(tmp_path: Path) -> None:
    started = threading.Event()
    release = threading.Event()

    def slow_runner(job, manifest_path):
        started.set()
        release.wait(timeout=2.0)
        out = job.export_dir / "gesture_recognizer.task"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"task-data")
        return TrainingRunResult(
            job_id=job.job_id,
            profile_id=job.profile_id,
            model_path=out,
            stdout="ok",
        )

    client = TrainingJobClient()
    manager = TrainingJobManager(client=client)

    # Monkeypatch runner on client via custom runner wrapper
    orig_run = client.run_local_training_job

    def wrapped_run(**kwargs):
        kwargs["runner"] = slow_runner
        return orig_run(**kwargs)

    client.run_local_training_job = wrapped_run  # type: ignore[method-assign]

    submitted = manager.submit_job(
        profile_id="profile_1",
        dataset_dir=tmp_path / "ds",
        export_dir=tmp_path / "exp",
        job_id="bg_job_1",
        run_async=True,
    )
    assert submitted["training_job_id"] == "bg_job_1"
    assert started.wait(timeout=2.0)
    assert manager.get_job("bg_job_1")["status"] == "running"

    release.set()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        snap = manager.get_job("bg_job_1")
        if snap["status"] == "success":
            break
        time.sleep(0.02)

    final = manager.get_job("bg_job_1")
    assert final["status"] == "success"
    assert final["outcome"] == "ready"
    assert final["artifact_ref"].endswith("gesture_recognizer.task")


def test_running_job_cannot_be_cancelled(tmp_path: Path) -> None:
    entered = threading.Event()
    finish = threading.Event()

    class BlockingClient(TrainingJobClient):
        def run_local_training_job(self, *args, **kwargs):
            entered.set()
            finish.wait(timeout=2.0)
            return {
                "status": "success",
                "outcome": "ready",
                "training_job_id": kwargs.get("job_id", "j"),
                "profile_id": kwargs.get("profile_id", "p"),
                "artifact_ref": "out.task",
                "stdout": "",
            }

    manager = TrainingJobManager(client=BlockingClient())
    manager.submit_job(
        profile_id="p1",
        dataset_dir=tmp_path / "ds",
        export_dir=tmp_path / "exp",
        job_id="active_job",
        run_async=True,
    )
    assert entered.wait(timeout=2.0)

    with pytest.raises(ValueError, match="Cannot cancel"):
        manager.cancel_job("active_job")

    finish.set()
