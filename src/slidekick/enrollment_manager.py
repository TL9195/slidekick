"""Service-level enrollment session coordinator for SlideKick R04."""

from __future__ import annotations

import re
import shutil
import threading
from pathlib import Path
from typing import Any

from .gesture_enrollment import EnrollmentSession

_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _validate_safe_id(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID_RE.match(value):
        raise ValueError(f"Invalid {field_name}: {value!r}")
    return value


class EnrollmentManager:
    """Manages isolated EnrollmentSession instances and their working directories."""

    def __init__(self, root_dir: str | Path) -> None:
        self._root_dir = Path(root_dir).resolve()
        self._root_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}

    def _session_dir(self, profile_id: str, enrollment_id: str) -> Path:
        safe_profile = _validate_safe_id(profile_id, "profile_id")
        safe_enrollment = _validate_safe_id(enrollment_id, "enrollment_id")
        target = (self._root_dir / safe_profile / safe_enrollment).resolve()
        if self._root_dir not in target.parents:
            raise ValueError("Resolved session path escapes root directory")
        return target

    def create_session(
        self,
        profile_id: str,
        enrollment_id: str,
        gesture_name: str,
        *,
        target_per_stage: int = 8,
    ) -> dict[str, Any]:
        with self._lock:
            safe_enrollment = _validate_safe_id(enrollment_id, "enrollment_id")
            if safe_enrollment in self._sessions:
                raise ValueError(
                    f"Enrollment session already exists: {safe_enrollment}"
                )

            session_dir = self._session_dir(profile_id, safe_enrollment)
            session_dir.mkdir(parents=True, exist_ok=False)

            session = EnrollmentSession(
                profile_id=profile_id,
                enrollment_id=safe_enrollment,
                gesture_name=gesture_name,
                target_per_stage=target_per_stage,
            )
            record = {
                "enrollment_id": safe_enrollment,
                "profile_id": profile_id,
                "gesture_name": gesture_name,
                "status": "in_progress",
                "session": session,
                "session_dir": session_dir,
                "manifest_file": None,
            }
            self._sessions[safe_enrollment] = record
            return self._snapshot(record)

    def get_session_status(self, enrollment_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._require_record(enrollment_id)
            return self._snapshot(record)

    def submit_sample(
        self,
        enrollment_id: str,
        image_base64: str,
        stage_id: str,
        capture_group_id: str,
    ) -> dict[str, Any]:
        with self._lock:
            record = self._require_record(enrollment_id)
            if record["status"] != "in_progress":
                raise ValueError(
                    f"Cannot submit sample when enrollment status is {record['status']}"
                )
            session: EnrollmentSession = record["session"]
            session_dir: Path = record["session_dir"]
            result = session.add_sample(
                base64_image=image_base64,
                guided_stage_id=stage_id,
                capture_group_id=capture_group_id,
                output_dir=session_dir,
            )
            if result.get("status") != "success":
                raise ValueError(result.get("message", "Sample validation failed"))
            return {
                "status": "success",
                "enrollment_id": enrollment_id,
                "stage_id": stage_id,
                "capture_group_id": capture_group_id,
                "sample_id": result.get("sample_id"),
                "progress": self._snapshot(record)["progress"],
            }

    def complete_enrollment(
        self,
        enrollment_id: str,
        *,
        previous_manifest: str | Path | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            record = self._require_record(enrollment_id)
            if record["status"] == "cancelled":
                raise ValueError("Cannot complete a cancelled enrollment session")
            if record["status"] == "completed" and record["manifest_file"]:
                return {
                    "status": "success",
                    "enrollment_id": enrollment_id,
                    "manifest_file": record["manifest_file"],
                    "session_dir": str(record["session_dir"]),
                }

            session: EnrollmentSession = record["session"]
            session_dir: Path = record["session_dir"]
            result = session.complete_session(
                storage_dir=session_dir,
                previous_manifest=previous_manifest,
            )
            if result.get("status") != "success":
                raise ValueError(result.get("message", "Enrollment is incomplete"))

            record["status"] = "completed"
            record["manifest_file"] = result.get("manifest_file")
            return {
                "status": "success",
                "enrollment_id": enrollment_id,
                "manifest_file": record["manifest_file"],
                "manifest": result.get("manifest"),
                "session_dir": str(session_dir),
            }

    def cancel_enrollment(self, enrollment_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._require_record(enrollment_id)
            if record["status"] == "completed":
                raise ValueError(
                    "Cannot cancel an already completed enrollment session"
                )

            session_dir: Path = record["session_dir"]
            if session_dir.exists():
                shutil.rmtree(session_dir, ignore_errors=True)
            record["status"] = "cancelled"
            record["manifest_file"] = None
            return {
                "status": "cancelled",
                "enrollment_id": enrollment_id,
            }

    def _require_record(self, enrollment_id: str) -> dict[str, Any]:
        safe_enrollment = _validate_safe_id(enrollment_id, "enrollment_id")
        record = self._sessions.get(safe_enrollment)
        if record is None:
            raise KeyError(f"Unknown enrollment_id: {safe_enrollment}")
        return record

    @staticmethod
    def _snapshot(record: dict[str, Any]) -> dict[str, Any]:
        session: EnrollmentSession = record["session"]
        samples = getattr(session, "samples", getattr(session, "_samples", []))
        target_per_stage = getattr(
            session, "target_per_stage", getattr(session, "_target_per_stage", 8)
        )
        stage_counts = {
            stage: sum(1 for s in samples if s.get("guided_stage_id") == stage)
            for stage in session.STAGES
        }
        return {
            "enrollment_id": record["enrollment_id"],
            "profile_id": record["profile_id"],
            "gesture_name": record["gesture_name"],
            "status": record["status"],
            "target_per_stage": target_per_stage,
            "total_samples": len(samples),
            "stage_counts": stage_counts,
            "progress": {
                "collected": len(samples),
                "target_total": len(session.STAGES) * target_per_stage,
                "by_stage": stage_counts,
            },
            "manifest_file": record["manifest_file"],
            "session_dir": str(record["session_dir"]),
        }
