# R04: Custom Gesture Enrollment & Training Orchestration

## Overview
This document covers the backend architecture, session lifecycle, background training orchestration, local HTTP API contract, security safeguards, test coverage, and Sprint 6 integration roadmap implemented for **SlideKick R04** (`feat/s5-r04-enrollment-orchestration`).

R04 bridges two subsystems:
1. **Low-level guided gesture capture & validation (`EnrollmentSession`)** — validates base64 JPEG samples, tracks 8 guided capture stages, stores images per capture group, and exports enrollment manifests.
2. **R03 grouped dataset preparation & WSL Model Maker training (`TrainingJobClient`, `training_pipeline.py`, `prepare_grouped_dataset.py`)** — prepares capture-group-aware datasets, trains custom MediaPipe models via Windows-to-WSL execution, evaluates candidate quality, and manages safe model activation/rollback.

---

## Core Modules & Responsibilities

### 1. Service-Level Enrollment Coordinator (`src/slidekick/enrollment_manager.py`)
`EnrollmentManager` wraps `EnrollmentSession` to coordinate multi-request HTTP workflows safely across concurrent sessions and user profiles.

- **Thread Safety:** Guards session creation, sample submission, status snapshots, completion, and cancellation behind a `threading.Lock`.
- **Identifier & Path Containment:**
  - Validates `profile_id` and `enrollment_id` against `^[a-z0-9][a-z0-9_-]{0,63}$`.
  - Resolves session directories strictly under `<root_dir>/<profile_id>/<enrollment_id>` and verifies containment via `.resolve()` to prevent directory traversal (`../`) or cross-profile sample mixing.
  - Rejects duplicate `enrollment_id` values so active or completed sessions cannot be silently overwritten.
- **Lifecycle Operations:**
  - `create_session(profile_id, enrollment_id, gesture_name, *, target_per_stage=8)` — initializes an isolated session directory and registers a new `EnrollmentSession`.
  - `get_session_status(enrollment_id)` — returns current session state (`in_progress`, `completed`, `cancelled`), per-stage sample counts across all 8 `EnrollmentSession.STAGES`, total collected vs. target counts, `session_dir`, and `manifest_file` (once completed).
  - `submit_sample(enrollment_id, image_base64, stage_id, capture_group_id)` — validates and persists a base64 image into the session directory under the specified guided stage and capture group, returning updated progress metrics.
  - `complete_enrollment(enrollment_id, *, previous_manifest=None)` — enforces stage completion requirements, exports `enrollment_manifest.json` (preserving prior enrolled classes when `previous_manifest` is supplied), and transitions the session to `completed`.
  - `cancel_enrollment(enrollment_id)` — removes in-progress session files from disk (`shutil.rmtree`) and marks the session `cancelled`. Blocks cancelling already `completed` sessions.

### 2. Capture-Group-Aware Training Handoff (`src/slidekick/training_job_client.py`)
`TrainingJobClient` connects R04 orchestration to R03's dataset preparation, WSL training runner, and candidate evaluation pipeline.

- **`run_local_training_job(...)`:** Validates training job parameters (`profile_id`, `dataset_dir`, `export_dir`, optional `job_id`, optional `manifest_path`) and executes `run_repo_wsl_training_job(...)` so R03's training script uses capture-group-aware partitions whenever `manifest_path` is provided.
- **`run_evaluated_pipeline(...)`:** Forwards `manifest_path` through the training runner into `run_training_pipeline(...)`, ensuring evaluated production candidate runs also use capture-group-aware partitions rather than falling back to image-level splits.
- **Separation of Candidate Training vs. Model Activation:** Candidate models exported by training jobs remain isolated in `export_dir` (`gesture_recognizer.task`) and never replace an active presentation model unless explicitly evaluated against `AcceptanceCriteria` and activated.

### 3. Background Training Job Orchestrator (`src/slidekick/training_job_manager.py`)
`TrainingJobManager` executes training jobs off the Flask HTTP request thread so the dashboard and session loop never block during model training.

- **Asynchronous Execution:** `submit_job(..., run_async=True)` registers a `queued` job record immediately and spawns a daemon `threading.Thread` (`_execute_job`) that updates job state (`queued` -> `running` / `training_model` -> `success` / `ready` or `error` / `failed`).
- **Synchronous Mode:** Supports `run_async=False` for deterministic execution in unit and integration tests.
- **Manifest Propagation:** Passes `manifest_path` directly to `TrainingJobClient.run_local_training_job(...)` so grouped dataset manifests carry through from enrollment export to WSL training.
- **Queue-Only Cancellation:** `cancel_job(job_id)` cancels jobs that are still `queued` and rejects cancellation requests (`ValueError`) once a job is `running` or in a terminal state (since the underlying WSL `subprocess.run()` call does not yet expose an active process kill handle).

### 4. Local HTTP API Layer (`src/slidekick/api_server.py`)
Extended `Backend` and `create_app(backend)` on `127.0.0.1:5001` while preserving existing security controls:
- **Host Binding & DNS Rebinding Protection:** Server binds only to `127.0.0.1` and rejects requests whose `Host` header is not in `{"127.0.0.1", "localhost"}` (`403 Forbidden`).
- **CSRF / Cross-Site Write Protection:** Non-`GET` endpoints require `Content-Type: application/json` (`415 Unsupported Media Type`), forcing CORS preflight checks that the local server does not approve.
- **Backwards-Compatible `Backend` Initialization:** `Backend.__init__` accepts optional `enrollment_manager`, `enrollment_dir`, `training_job_client`, and `training_job_manager` instances, instantiating sensible defaults when omitted.

---

## HTTP API Reference

### Enrollment Endpoints

| Method | Endpoint | Description | Status Codes |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/enrollments` | Create a new enrollment session (`profile_id`, `enrollment_id`, `gesture_name`, optional `target_per_stage`) | `201 Created`, `400 Bad Request` |
| `GET` | `/api/enrollments/<enrollment_id>` | Retrieve session status, stage counts, and manifest location | `200 OK`, `400 Bad Request`, `404 Not Found` |
| `POST` | `/api/enrollments/<enrollment_id>/samples` | Submit a base64 JPEG sample (`image_base64`, `stage_id`, `capture_group_id`) | `200 OK`, `400 Bad Request`, `404 Not Found` |
| `POST` | `/api/enrollments/<enrollment_id>/complete` | Validate stage completeness and export `enrollment_manifest.json` (optional `previous_manifest`) | `200 OK`, `400 Bad Request`, `404 Not Found` |
| `POST` | `/api/enrollments/<enrollment_id>/cancel` | Cancel an in-progress session and delete temporary sample files | `200 OK`, `400 Bad Request`, `404 Not Found` |

### Training Job Endpoints

| Method | Endpoint | Description | Status Codes |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/training/jobs` | Enqueue a training job (`profile_id`, `dataset_dir`, `export_dir`, optional `job_id`, `manifest_path`, `run_async=True`) | `202 Accepted` (async), `200 OK` (sync), `400 Bad Request` |
| `GET` | `/api/training/jobs/<job_id>` | Poll live training job stage, status, outcome, and `artifact_ref` | `200 OK`, `404 Not Found` |
| `POST` | `/api/training/jobs/<job_id>/cancel` | Cancel a `queued` training job before execution begins | `200 OK`, `404 Not Found`, `409 Conflict` |

---

## End-to-End R04 Workflow

```text
1. POST /api/enrollments
   └─> EnrollmentManager creates isolated <root>/<profile_id>/<enrollment_id> session

2. POST /api/enrollments/<id>/samples  (across all 8 guided stages)
   └─> EnrollmentSession validates image, stores sample under capture_group_id, updates counts

3. POST /api/enrollments/<id>/complete
   └─> EnrollmentSession exports enrollment_manifest.json (merging previous_manifest if provided)

4. prepare_grouped_dataset(...)  [R03]
   └─> Combines positive enrollment manifest + negative ('none') manifest into grouped dataset + manifest

5. POST /api/training/jobs  (with manifest_path)
   └─> TrainingJobManager runs TrainingJobClient -> WSL Model Maker in background thread
   └─> Exports candidate gesture_recognizer.task without overwriting active model

6. GET /api/training/jobs/<job_id>
   └─> Returns status="success", outcome="ready", artifact_ref="<export_dir>/gesture_recognizer.task"

7. Candidate Evaluation & Activation Gate  [R03/R04]
   └─> Evaluates candidate against AcceptanceCriteria; rejected candidates preserve existing active model