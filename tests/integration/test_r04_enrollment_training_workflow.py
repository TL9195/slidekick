import base64
import io
import json
import sys
from pathlib import Path

from PIL import Image

_TRAINING_SCRIPTS = str(Path(__file__).resolve().parents[2] / "training" / "scripts")
if _TRAINING_SCRIPTS not in sys.path:
    sys.path.insert(0, _TRAINING_SCRIPTS)

from slidekick.enrollment_manager import EnrollmentManager
from slidekick.gesture_enrollment import EnrollmentSession
from slidekick.recognition.model_acceptance import AcceptanceCriteria
from slidekick.recognition.model_inference import calculate_model_hash
from slidekick.recognition.training_runner import TrainingRunResult
from slidekick.training_job_client import TrainingJobClient
from slidekick.training_job_manager import TrainingJobManager
from training.scripts.prepare_grouped_dataset import prepare_grouped_dataset


def _jpeg_b64(color=(40, 160, 90)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), color=color).save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_end_to_end_enrollment_to_grouped_dataset_and_training(
    tmp_path: Path, monkeypatch
) -> None:
    manager = EnrollmentManager(tmp_path / "enrollments")
    manager.create_session(
        "profile_1", "enroll_e2e_1", "peace_sign", target_per_stage=1
    )

    img = _jpeg_b64()
    for idx, stage in enumerate(EnrollmentSession.STAGES):
        manager.submit_sample("enroll_e2e_1", img, stage, f"peace_grp_{idx}")

    completed = manager.complete_enrollment("enroll_e2e_1")
    manifest_file = Path(completed["manifest_file"])
    assert manifest_file.exists()

    # Build negative ('none') samples and manifest for R03 grouped dataset prep
    neg_dir = tmp_path / "negatives"
    neg_dir.mkdir()
    neg_samples = []
    for idx in range(4):
        fname = f"none_{idx:02d}.jpg"
        (neg_dir / fname).write_bytes(base64.b64decode(_jpeg_b64((20, 20, 20))))
        neg_samples.append(
            {
                "gesture_id": "none",
                "image_ref": fname,
                "capture_group_id": f"none_grp_{idx}",
                "guided_stage_id": "background",
            }
        )
    neg_manifest = tmp_path / "neg_manifest.json"
    neg_manifest.write_text(json.dumps({"samples": neg_samples}), encoding="utf-8")

    dataset_dir, grouped_manifest = prepare_grouped_dataset(
        manifest_file,
        Path(completed["session_dir"]),
        neg_manifest,
        neg_dir,
        tmp_path / "prepared",
    )
    assert dataset_dir.exists()
    assert grouped_manifest.exists()

    # Run mocked WSL training through TrainingJobManager
    export_dir = tmp_path / "export"
    captured_manifest: dict[str, Path | None] = {}

    def fake_wsl_runner(job, passed_manifest=None):
        captured_manifest["path"] = passed_manifest
        export_dir.mkdir(parents=True, exist_ok=True)
        model_path = export_dir / "gesture_recognizer.task"
        model_path.write_bytes(b"candidate-task-bytes")
        return TrainingRunResult(
            job_id=job.job_id,
            profile_id=job.profile_id,
            model_path=model_path,
            stdout="mocked wsl training complete",
        )

    monkeypatch.setattr(
        "slidekick.training_job_client.run_repo_wsl_training_job", fake_wsl_runner
    )

    job_manager = TrainingJobManager(client=TrainingJobClient())
    job_rec = job_manager.submit_job(
        profile_id="profile_1",
        dataset_dir=dataset_dir,
        export_dir=export_dir,
        job_id="e2e_job_1",
        manifest_path=grouped_manifest,
        run_async=False,
    )
    assert job_rec["status"] == "success"
    assert job_rec["outcome"] == "ready"
    assert captured_manifest["path"] == grouped_manifest
    assert Path(job_rec["artifact_ref"]).exists()

    # Verify rejected candidate does not overwrite existing active model
    active_path = tmp_path / "active.task"
    backup_path = tmp_path / "backup.task"
    active_path.write_bytes(b"existing-active-model")

    model_file = Path(job_rec["artifact_ref"])
    sha = calculate_model_hash(model_file)
    assert len(sha) == 64

    monkeypatch.setattr(
        "slidekick.recognition.training_pipeline.evaluate_candidate_model",
        lambda **kwargs: type(
            "EvalCand",
            (),
            {
                "model_sha256": sha,
                "evaluation": type(
                    "Eval", (), {"samples": [], "labels": [], "metrics_by_label": {}}
                )(),
            },
        )(),
    )
    monkeypatch.setattr(
        "slidekick.recognition.training_pipeline.assess_candidate",
        lambda **kwargs: type(
            "Decision", (), {"accepted": False, "reasons": ["low recall"]}
        )(),
    )

    eval_res = TrainingJobClient().run_evaluated_pipeline(
        profile_id="profile_1",
        dataset_dir=dataset_dir,
        export_dir=tmp_path / "eval_export",
        criteria=AcceptanceCriteria(
            min_samples_per_class=1,
            min_precision=0.5,
            min_recall=0.5,
            max_none_false_positive_rate=0.5,
            max_gesture_confusion_rate=0.5,
        ),
        new_gesture="peace_sign",
        existing_gestures=[],
        active_path=active_path,
        backup_path=backup_path,
        manifest_path=grouped_manifest,
        runner=fake_wsl_runner,
    )
    assert eval_res["status"] == "rejected"
    assert active_path.read_bytes() == b"existing-active-model"
    assert not backup_path.exists()
