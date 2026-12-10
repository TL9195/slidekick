"""Background training-job manager for SlideKick R04."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

from .training_job_client import TrainingJobClient

logger = logging.getLogger(__name__)


class TrainingJobManager:
    """Coordinates queued/background training jobs without blocking HTTP handlers."""

    def __init__(self, client: TrainingJobClient | None = None) -> None:
        self._client = client if client is not None else TrainingJobClient()
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._threads: dict[str, threading.Thread] = {}

    def submit_job(
        self,
        *,
        profile_id: str,
        dataset_dir: str | Path,
        export_dir: str | Path,
        job_id: str | None = None,
        manifest_path: str | Path | None = None,
        run_async: bool = True,
    ) -> dict[str, Any]:
        resolved_id = job_id or f"job_{uuid4().hex[:12]}"

        with self._lock:
            if resolved_id in self._jobs:
                raise ValueError(f"Training job already exists: {resolved_id}")

            record: dict[str, Any] = {
                "training_job_id": resolved_id,
                "profile_id": profile_id,
                "dataset_dir": str(dataset_dir),
                "export_dir": str(export_dir),
                "manifest_path": (
                    str(manifest_path) if manifest_path is not None else None
                ),
                "stage": "queued",
                "status": "queued",
                "outcome": None,
                "artifact_ref": None,
                "error": None,
            }

            self._jobs[resolved_id] = record

        if not run_async:
            self._execute_job(resolved_id)
            return self.get_job(resolved_id)

        worker = threading.Thread(
            target=self._execute_job,
            args=(resolved_id,),
            daemon=True,
        )

        with self._lock:
            self._threads[resolved_id] = worker

        worker.start()

        return self.get_job(resolved_id)

    def _execute_job(self, job_id: str) -> None:
        """Execute training and record a terminal success or failure state."""

        with self._lock:
            record = self._jobs.get(job_id)

            if record is None or record["status"] == "cancelled":
                return

            record["stage"] = "training_model"
            record["status"] = "running"

        try:
            result = self._client.run_local_training_job(
                profile_id=record["profile_id"],
                dataset_dir=record["dataset_dir"],
                export_dir=record["export_dir"],
                job_id=job_id,
                manifest_path=record["manifest_path"],
            )

            if not isinstance(result, dict):
                raise TypeError("Invalid training job response")

        except Exception:
            logger.exception("Unexpected training job failure")

            result = {
                "status": "error",
                "outcome": "failed",
                "message": "Unexpected training failure",
            }

        with self._lock:
            current = self._jobs.get(job_id)

            if current is None:
                return

            if result.get("status") == "success":
                current["stage"] = "ready"
                current["status"] = "success"
                current["outcome"] = result.get("outcome", "ready")
                current["artifact_ref"] = result.get("artifact_ref")
            else:
                current["stage"] = "failed"
                current["status"] = "error"
                current["outcome"] = result.get("outcome", "failed")
                current["error"] = result.get("message", "Training job failed")
                current["artifact_ref"] = None

    def get_job(self, job_id: str) -> dict[str, Any]:
        """Return a snapshot of the requested training job."""

        with self._lock:
            record = self._jobs.get(job_id)

            if record is None:
                raise KeyError(f"Unknown training job: {job_id}")

            return dict(record)

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        """Cancel a queued training job before execution begins."""

        with self._lock:
            record = self._jobs.get(job_id)

            if record is None:
                raise KeyError(f"Unknown training job: {job_id}")

            if record["status"] != "queued":
                raise ValueError(f"Cannot cancel job in status {record['status']!r}")

            record["status"] = "cancelled"
            record["stage"] = "cancelled"
            record["outcome"] = "cancelled"

            return dict(record)
