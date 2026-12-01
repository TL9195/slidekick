"""R04 training orchestration client for SlideKick.

Supports both:
1. Direct invocation of R03's local/WSL training runner and evaluation/activation
   pipeline (`run_local_training_job`, `run_evaluated_pipeline`).
2. HTTP requests against a standalone R03 training service when configured.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import requests

from .recognition.model_acceptance import AcceptanceCriteria
from .recognition.training_job import TrainingJob
from .recognition.training_pipeline import run_training_pipeline
from .recognition.training_runner import TrainingRunResult, run_repo_wsl_training_job


class TrainingJobClient:
    def __init__(self, ml_service_url: str = "http://127.0.0.1:5005"):
        self.ml_service_url = ml_service_url.rstrip("/")

    def run_local_training_job(
        self,
        profile_id: str,
        dataset_dir: str | Path,
        export_dir: str | Path,
        *,
        job_id: str | None = None,
        manifest_path: str | Path | None = None,
        runner: Callable[[TrainingJob, Path | None], TrainingRunResult] | None = None,
    ) -> dict:
        """Execute a TrainingJob via Diego's WSL training runner and return status."""
        resolved_job_id = job_id or f"job_{uuid4().hex[:12]}"
        job = TrainingJob(
            job_id=resolved_job_id,
            profile_id=profile_id,
            dataset_dir=Path(dataset_dir),
            export_dir=Path(export_dir),
        )
        resolved_manifest = Path(manifest_path) if manifest_path is not None else None
        execute = runner or run_repo_wsl_training_job

        try:
            run_result = execute(job, resolved_manifest)
        except (ValueError, RuntimeError, OSError) as exc:
            return {
                "status": "error",
                "outcome": "failed",
                "training_job_id": resolved_job_id,
                "message": str(exc),
            }

        return {
            "status": "success",
            "outcome": "ready",
            "training_job_id": run_result.job_id,
            "profile_id": run_result.profile_id,
            "artifact_ref": str(run_result.model_path),
            "stdout": run_result.stdout,
        }

    def run_evaluated_pipeline(
        self,
        profile_id: str,
        dataset_dir: str | Path,
        export_dir: str | Path,
        criteria: AcceptanceCriteria,
        new_gesture: str,
        existing_gestures: list[str],
        active_path: str | Path,
        backup_path: str | Path,
        *,
        job_id: str | None = None,
        manifest_path: str | Path | None = None,
        runner: Callable[[TrainingJob], TrainingRunResult] | None = None,
    ) -> dict:
        """Train, evaluate, check acceptance criteria, and activate if accepted."""
        resolved_job_id = job_id or f"job_{uuid4().hex[:12]}"
        job = TrainingJob(
            job_id=resolved_job_id,
            profile_id=profile_id,
            dataset_dir=Path(dataset_dir),
            export_dir=Path(export_dir),
        )
        resolved_manifest = Path(manifest_path) if manifest_path is not None else None
        effective_runner = runner or (
            lambda target_job: run_repo_wsl_training_job(target_job, resolved_manifest)
        )

        try:
            activated_path = run_training_pipeline(
                job=job,
                runner=effective_runner,
                criteria=criteria,
                new_gesture=new_gesture,
                existing_gestures=existing_gestures,
                active_path=Path(active_path),
                backup_path=Path(backup_path),
            )
        except ValueError as exc:
            return {
                "status": "rejected",
                "outcome": "rejected",
                "training_job_id": resolved_job_id,
                "message": str(exc),
            }
        except (RuntimeError, OSError) as exc:
            return {
                "status": "error",
                "outcome": "failed",
                "training_job_id": resolved_job_id,
                "message": str(exc),
            }

        return {
            "status": "success",
            "outcome": "ready",
            "training_job_id": resolved_job_id,
            "profile_id": profile_id,
            "active_model_path": str(activated_path),
        }

    def _request(
        self, method: str, path: str, *, payload: dict | None = None, timeout: int = 10
    ) -> dict:
        try:
            if method == "POST":
                response = requests.post(
                    f"{self.ml_service_url}{path}", json=payload, timeout=timeout
                )
            else:
                response = requests.get(f"{self.ml_service_url}{path}", timeout=timeout)
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                return {
                    "status": "error",
                    "message": "ML service returned a non-object response",
                }
            return result
        except (requests.RequestException, ValueError) as exc:
            return {"status": "error", "message": f"ML service request failed: {exc}"}

    def request_training(
        self,
        profile_id: str,
        dataset_ref: str,
        class_manifest: list[dict],
        dataset_version: str = "1.0",
        *,
        request_id: str | None = None,
        active_model_version: str | None = None,
    ) -> dict:
        """Submit a candidate dataset; request_id can be reused for safe retries.

        R03 must implement request-id idempotency. Reusing an ID does not by
        itself prevent duplicate jobs on an uncooperative service.
        """
        payload = {
            "request_id": request_id or str(uuid4()),
            "profile_id": profile_id,
            "dataset_ref": dataset_ref,
            "dataset_version": dataset_version,
            "class_manifest": class_manifest,
        }
        if active_model_version is not None:
            payload["active_model_version"] = active_model_version
        return self._request("POST", "/train", payload=payload)

    def poll_status(self, training_job_id: str) -> dict:
        """Fetch R03's reported stage; never fabricate progress percentages."""
        if not training_job_id or "/" in training_job_id or "?" in training_job_id:
            return {"status": "error", "message": "Invalid training_job_id"}
        return self._request("GET", f"/status/{training_job_id}", timeout=5)

    def cancel_training(self, request_id: str, training_job_id: str) -> dict:
        return self._request(
            "POST",
            "/cancel",
            payload={
                "request_id": request_id,
                "training_job_id": training_job_id,
                "action": "cancel",
            },
        )

    def request_activation(
        self,
        profile_id: str,
        model_version: str,
        artifact_ref: str,
        *,
        request_id: str | None = None,
    ) -> dict:
        """Request R03 load verification via proposed /activate endpoint.

        Caller must persist the new active model/profile ONLY after verifying
        R03's success response and active_model_version.
        """
        return self._request(
            "POST",
            "/activate",
            payload={
                "request_id": request_id or str(uuid4()),
                "profile_id": profile_id,
                "model_version": model_version,
                "artifact_ref": artifact_ref,
            },
        )
