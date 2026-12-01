from pathlib import Path
from unittest.mock import Mock

from slidekick.recognition.model_acceptance import AcceptanceCriteria
from slidekick.recognition.model_inference import calculate_model_hash
from slidekick.recognition.training_job import TrainingJob
from slidekick.recognition.training_runner import TrainingRunResult
from slidekick.training_job_client import TrainingJobClient


def mock_response(value):
    return Mock(raise_for_status=Mock(), json=Mock(return_value=value))


def _criteria() -> AcceptanceCriteria:
    return AcceptanceCriteria(
        min_samples_per_class=1,
        min_precision=0.5,
        min_recall=0.5,
        max_none_false_positive_rate=0.5,
        max_gesture_confusion_rate=0.5,
    )


def test_training_request_id_is_reusable(monkeypatch):
    captured = []

    def post(url, json, timeout):
        captured.append((url, json, timeout))
        return mock_response({"training_job_id": "job_1", "accepted": True})

    monkeypatch.setattr("slidekick.training_job_client.requests.post", post)
    client = TrainingJobClient()
    result = client.request_training(
        "profile_1", "data/manifest.json", [], request_id="request_1"
    )
    assert result["training_job_id"] == "job_1"
    assert captured[0][1]["request_id"] == "request_1"
    assert "active_model_version" not in captured[0][1]


def test_activation_only_requests_not_automatically_persists(monkeypatch):
    captured = []

    def post(url, json, timeout):
        captured.append((url, json))
        return mock_response({"success": True, "active_model_version": "v2"})

    monkeypatch.setattr("slidekick.training_job_client.requests.post", post)
    result = TrainingJobClient().request_activation("profile_1", "v2", "models/v2.task")
    assert result["active_model_version"] == "v2"
    assert captured[0][0].endswith("/activate")


def test_malformed_service_response_is_error(monkeypatch):
    monkeypatch.setattr(
        "slidekick.training_job_client.requests.get",
        lambda url, timeout: mock_response([]),
    )
    assert TrainingJobClient().poll_status("job_1")["status"] == "error"


def test_bad_status_id_is_rejected():
    assert TrainingJobClient().poll_status("../bad")["status"] == "error"


def test_run_evaluated_pipeline_forwards_manifest_to_wsl_runner(
    tmp_path: Path, monkeypatch
):
    dataset_dir = tmp_path / "dataset"
    dataset_dir.mkdir()
    export_dir = tmp_path / "export"
    manifest_path = tmp_path / "grouped_manifest.json"
    manifest_path.write_text('{"samples": []}', encoding="utf-8")
    active_path = tmp_path / "active.task"
    backup_path = tmp_path / "backup.task"
    active_path.write_bytes(b"old-active")

    recorded: dict[str, object] = {}

    def fake_wsl_runner(job: TrainingJob, passed_manifest: Path | None):
        recorded["job_id"] = job.job_id
        recorded["manifest"] = passed_manifest
        (export_dir / "partitions" / "test").mkdir(parents=True)
        model_path = export_dir / "gesture_recognizer.task"
        model_path.write_bytes(b"candidate-bytes")
        recorded["sha256"] = calculate_model_hash(model_path)
        return TrainingRunResult(
            job_id=job.job_id,
            profile_id=job.profile_id,
            model_path=model_path,
            stdout="ok",
        )

    def fake_activate(candidate_path, active_path, backup_path):
        active_path.write_bytes(candidate_path.read_bytes())
        return active_path

    monkeypatch.setattr(
        "slidekick.training_job_client.run_repo_wsl_training_job", fake_wsl_runner
    )
    monkeypatch.setattr(
        "slidekick.recognition.training_pipeline.activate_model", fake_activate
    )
    monkeypatch.setattr(
        "slidekick.recognition.training_pipeline.evaluate_candidate_model",
        lambda model_path, evaluation_dir, labels: Mock(
            model_sha256=recorded["sha256"],
            evaluation=Mock(
                samples=[],
                labels=labels,
                metrics_by_label={},
            ),
        ),
    )
    monkeypatch.setattr(
        "slidekick.recognition.training_pipeline.assess_candidate",
        lambda evaluation, criteria, new_gesture, existing_gestures: Mock(
            accepted=True, reasons=[]
        ),
    )

    result = TrainingJobClient().run_evaluated_pipeline(
        profile_id="profile_1",
        dataset_dir=dataset_dir,
        export_dir=export_dir,
        criteria=_criteria(),
        new_gesture="peace_sign",
        existing_gestures=["pinch"],
        active_path=active_path,
        backup_path=backup_path,
        job_id="eval_job_1",
        manifest_path=manifest_path,
    )

    assert result["status"] == "success"
    assert recorded["job_id"] == "eval_job_1"
    assert recorded["manifest"] == manifest_path
    assert active_path.read_bytes() == b"candidate-bytes"


def test_run_evaluated_pipeline_missing_test_partition_rejects_and_keeps_active(
    tmp_path: Path, monkeypatch
):
    dataset_dir = tmp_path / "dataset"
    dataset_dir.mkdir()
    export_dir = tmp_path / "export"
    active_path = tmp_path / "active.task"
    backup_path = tmp_path / "backup.task"
    active_path.write_bytes(b"keep-me")

    def fake_wsl_runner(job: TrainingJob, passed_manifest: Path | None):
        export_dir.mkdir(parents=True)
        model_path = export_dir / "gesture_recognizer.task"
        model_path.write_bytes(b"candidate-bytes")
        return TrainingRunResult(
            job_id=job.job_id,
            profile_id=job.profile_id,
            model_path=model_path,
            stdout="ok",
        )

    monkeypatch.setattr(
        "slidekick.training_job_client.run_repo_wsl_training_job", fake_wsl_runner
    )

    result = TrainingJobClient().run_evaluated_pipeline(
        profile_id="profile_1",
        dataset_dir=dataset_dir,
        export_dir=export_dir,
        criteria=_criteria(),
        new_gesture="peace_sign",
        existing_gestures=["pinch"],
        active_path=active_path,
        backup_path=backup_path,
        job_id="eval_job_missing_test",
    )

    assert result["status"] == "rejected"
    assert result["outcome"] == "rejected"
    assert active_path.read_bytes() == b"keep-me"
