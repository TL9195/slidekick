"""Local HTTP API so the React dashboard can drive SlideKick.

The dashboard controls everything: starting a session turns the camera on and
ending it turns the camera off. The server runs in a background thread, because
OpenCV needs the main thread on macOS. It binds to 127.0.0.1 only. The browser reaches
it through the Vite dev server's /api proxy (frontend/vite.config.ts).
"""

import dataclasses
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from flask import Flask, Response, jsonify, request

from .command_policy import (
    PROFILE_BINDABLE_COMMANDS,
    InvalidGestureBindingError,
    validate_gesture_bindings,
)
from .contracts import SessionState
from .enrollment_manager import EnrollmentManager
from .gesture_profile import default_bindings, load_bindings, save_bindings
from .profile_store import ProfileStore
from .recognition.camera import list_cameras, resolve_camera
from .recognition.swipe_recognizer import GestureCalibration
from .session_controller import InvalidTransitionError
from .session_coordinator import (
    PresentationCommandError,
    ProfileChangeError,
    SessionCoordinator,
)
from .training_job_client import TrainingJobClient
from .training_job_manager import TrainingJobManager

logger = logging.getLogger(__name__)

API_HOST = "127.0.0.1"
API_PORT = 5001

# The GestureCalibration fields the Settings page can change. Must match
# backendField in frontend/src/settings/calibrationSettings.ts.
CALIBRATION_FIELDS = (
    "min_displacement",
    "max_swipe_duration",
    "confidence_threshold",
    "swipe_cooldown",
)

# Gestures the Settings page can bind: the dynamic swipes recognition emits.
BINDABLE_GESTURES = ("swipe_left", "swipe_right")

SESSION_ACTIONS = ("start", "pause", "resume", "end")

# Requests from any other host are refused, so a web page cannot use DNS
# rebinding to reach this API.
ALLOWED_HOSTNAMES = {"127.0.0.1", "localhost"}


class CalibrationError(ValueError):
    """The submitted calibration is malformed or fails GestureCalibration checks."""


def parse_calibration(data: Any, base: GestureCalibration) -> GestureCalibration:
    """Apply the editable fields in data to base. Raises CalibrationError."""
    if not isinstance(data, dict) or set(data) != set(CALIBRATION_FIELDS):
        raise CalibrationError(f"Expected exactly these fields: {CALIBRATION_FIELDS}")

    for name, value in data.items():
        # bool is an int subclass, so reject it explicitly.
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise CalibrationError(f"{name} must be a number")

    try:
        return dataclasses.replace(base, **{k: float(v) for k, v in data.items()})
    except OverflowError as exc:
        raise CalibrationError(
            "Calibration values must be within the supported numeric range."
        ) from exc
    except ValueError as exc:
        raise CalibrationError(str(exc)) from exc


def calibration_fields(calibration: GestureCalibration) -> dict[str, float]:
    return {name: getattr(calibration, name) for name in CALIBRATION_FIELDS}


def load_calibration(path: Path | None) -> GestureCalibration:
    """Read the saved calibration, falling back to defaults if missing or bad."""
    default = GestureCalibration()
    if path is None or not path.exists():
        return default
    try:
        return parse_calibration(json.loads(path.read_text(encoding="utf-8")), default)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, CalibrationError):
        logger.warning("Ignoring unreadable calibration file %s", path, exc_info=True)
        return default


def load_camera_id(path: Path | None) -> str | None:
    """The saved camera's unique ID, or None if nothing valid is saved."""
    try:
        camera_id = json.loads(path.read_text())["id"] if path else None
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return None
    return camera_id if isinstance(camera_id, str) else None


class CameraError(ValueError):
    """The submitted camera is not one of the connected cameras."""


class Backend:
    """Thread-safe facade over the session that the camera loop and the HTTP
    API share.
    """

    def __init__(
        self,
        coordinator: SessionCoordinator,
        calibration_path: Path | None = None,
        camera_path: Path | None = None,
        profile_dir: Path | None = None,
        bindings_path: Path | None = None,
        enrollment_manager: EnrollmentManager | None = None,
        enrollment_dir: Path | None = None,
        training_job_client: TrainingJobClient | None = None,
        training_job_manager: TrainingJobManager | None = None,
    ) -> None:
        self.coordinator = coordinator
        self.profile_store = (
            ProfileStore(profile_dir) if profile_dir is not None else None
        )
        self.calibration_path = calibration_path
        self.calibration = load_calibration(calibration_path)
        # Saved gesture-to-command bindings replace the controller's defaults.
        self.bindings_path = bindings_path
        if bindings_path is not None:
            coordinator.gestures.set_gesture_bindings(load_bindings(bindings_path))
        # The chosen camera is saved by unique ID, because indexes shift
        # when an iPhone connects or disconnects.
        self.camera_path = camera_path
        self.camera_id = load_camera_id(camera_path)
        # The camera the loop should use, a list_cameras() entry. The camera
        # loop switches whenever its id changes.
        self.active_camera: dict[str, Any] | None = None
        # The camera in use before a switch, restored if the switch fails.
        self._switching_from: dict[str, Any] | None = None
        # Why the camera isn't the one selected, shown on the Session page.
        self.camera_message: str | None = None
        # off -> starting (session started) -> ready -> off (session ended),
        # or starting -> error if the camera never opens.
        self.camera = "off"
        self._started = threading.Event()
        # Set by the dashboard's Quit button; the app loop exits when it sees it.
        self.quitting = False
        # Open dashboards, counted by their /api/alive connections. When the
        # app owns the dashboard window, closing it quits the app.
        self.quit_when_dashboard_closes = False
        self._dashboards = 0
        # Latest camera frame (JPEG) for the dashboard preview.
        self._frame: bytes | None = None
        self._frame_id = 0
        self._frame_ready = threading.Condition()
        self.last_gesture: dict[str, Any] | None = None
        self._gesture_id = 0
        self._lock = threading.Lock()
        self.enrollment_manager = (
            enrollment_manager
            if enrollment_manager is not None
            else EnrollmentManager(
                enrollment_dir
                if enrollment_dir is not None
                else Path(".slidekick_enrollments")
            )
        )
        self.training_job_client = (
            training_job_client
            if training_job_client is not None
            else TrainingJobClient()
        )
        self.training_job_manager = (
            training_job_manager
            if training_job_manager is not None
            else TrainingJobManager(self.training_job_client)
        )
        self.training_jobs: dict[str, dict[str, Any]] = {}

    @property
    def state(self):
        return self.coordinator.state

    def start(self):
        def start():
            event = self.coordinator.start()
            # A missing camera (phone out of range) falls back to the
            # built-in one rather than failing the session.
            self.active_camera = resolve_camera(list_cameras(), self.camera_id)
            self._switching_from = None
            self.camera_message = None
            if self.camera != "ready":
                self.camera = "starting"
            self._started.set()
            return event

        return self._act(start)

    def pause(self):
        return self._act(self.coordinator.pause)

    def resume(self):
        return self._act(self.coordinator.resume)

    def end(self):
        return self._act(self.coordinator.end)

    def _act(self, action):
        with self._lock:
            event = action()
            # A gesture from before a session change must not reappear as new.
            self.last_gesture = None
            return event

    def handle_event(self, event: Any) -> bool:
        """Recognition callback. Never raises, so a failed keystroke does not
        stop the camera loop; the failure is reported via presentation_error.
        """
        with self._lock:
            try:
                handled = self.coordinator.handle_event(event)
            except PresentationCommandError:
                return False
            if handled:
                self._gesture_id += 1
                self.last_gesture = {
                    "id": self._gesture_id,
                    "gesture": self.coordinator.gestures.gesture_bindings[
                        event["gesture"]
                    ],
                    "confidence": event.get("confidence"),
                }
            return handled

    def wait_for_start(self) -> None:
        """Block until a session is started. The camera loop waits here."""
        self._started.wait()

    def should_stop_camera(self) -> bool:
        return self.quitting or self.state is SessionState.ENDED

    def quit(self) -> None:
        """Ask the whole app to exit. A running camera loop stops on its next
        frame, and an idle app loop is woken from wait_for_start.
        """
        self.quitting = True
        self._started.set()

    def dashboard_connected(self) -> None:
        with self._lock:
            self._dashboards += 1

    def dashboard_disconnected(self, grace: float = 5.0) -> None:
        """A dashboard went away. Quit unless one is back within grace seconds,
        which is what a page reload looks like.
        """
        with self._lock:
            self._dashboards -= 1
        timer = threading.Timer(grace, self._quit_if_no_dashboard)
        timer.daemon = True
        timer.start()

    def _quit_if_no_dashboard(self) -> None:
        if self.quit_when_dashboard_closes and self._dashboards == 0:
            self.quit()

    def camera_ready(self) -> None:
        """The camera opened, at session start or after a switch."""
        self.camera = "ready"
        self._switching_from = None

    def set_frame(self, jpeg: bytes) -> None:
        with self._frame_ready:
            self._frame = jpeg
            self._frame_id += 1
            self._frame_ready.notify_all()

    def frames(self, timeout: float = 2.0):
        """Yield each new camera frame. Ends when no frame arrives within
        timeout seconds, which is how a stream ends after the camera stops.
        """
        last = -1
        while True:
            with self._frame_ready:
                if not self._frame_ready.wait_for(
                    lambda last=last: (
                        self._frame is not None and self._frame_id != last
                    ),
                    timeout,
                ):
                    return
                last, frame = self._frame_id, self._frame
            yield frame

    def camera_stopped(self) -> None:
        """The camera loop exited: the session ended, the camera window was
        closed, or the camera never opened.
        """
        with self._lock:
            self._started.clear()
            self.camera = "off" if self.camera == "ready" else "error"
            with self._frame_ready:
                self._frame = None
            # Without a camera there is no session. Paused cannot end directly
            # (docs/session-state-model.md), so resume first.
            if self.state is SessionState.PAUSED:
                self.coordinator.resume()
            if self.state is SessionState.RUNNING:
                self.coordinator.end()
            self.last_gesture = None

    def get_camera(self) -> dict[str, Any] | None:
        return self.active_camera

    def _save_camera_id(self, camera_id: str | None) -> None:
        self.camera_id = camera_id
        if self.camera_path is not None:
            self.camera_path.parent.mkdir(parents=True, exist_ok=True)
            self.camera_path.write_text(json.dumps({"id": camera_id}))

    def _switch_to(self, camera: dict[str, Any]) -> None:
        """Point the camera loop at camera. Call with the lock held."""
        if self.camera in ("starting", "ready") and self.active_camera is not None:
            if camera["id"] == self.active_camera["id"]:
                return
            # The camera the loop has open, which keeps streaming until the
            # loop calls camera_ready (switched) or camera_switch_failed. A
            # second choice during a switch must not replace it.
            if self._switching_from is None:
                self._switching_from = self.active_camera
        self.active_camera = camera

    def cameras(self) -> dict[str, Any]:
        cameras = list_cameras()
        with self._lock:
            in_use = self.camera in ("starting", "ready") and self.active_camera
            selected = in_use or resolve_camera(cameras, self.camera_id)
        return {
            "cameras": [{"id": c["id"], "name": c["name"]} for c in cameras],
            "selected": selected["id"] if selected else None,
        }

    def set_camera(self, data: Any) -> dict[str, Any]:
        """Select a camera by unique ID. Works during a session: the loop
        switches to it on its next frame.
        """
        camera_id = data.get("id") if isinstance(data, dict) else None
        camera = next((c for c in list_cameras() if c["id"] == camera_id), None)
        if camera is None:
            raise CameraError("Unknown camera")
        with self._lock:
            self._save_camera_id(camera["id"])
            self.camera_message = None
            self._switch_to(camera)
        return self.cameras()

    def camera_switch_failed(self) -> None:
        """The loop couldn't open the new camera and kept the old one."""
        with self._lock:
            failed, working = self.active_camera, self._switching_from
            if failed is None or working is None:
                return
            self.camera_message = (
                f"Couldn't switch to {failed['name']}, still using {working['name']}."
            )
            self.active_camera = working
            self._switching_from = None
            self._save_camera_id(working["id"])
            self.camera = "ready"

    def camera_lost(self) -> bool:
        """The open camera stopped sending frames (phone locked or out of
        range). Switch to another camera if there is one.
        """
        lost = self.active_camera
        others = [c for c in list_cameras() if lost is None or c["id"] != lost["id"]]
        fallback = resolve_camera(others, None)
        if lost is None or fallback is None:
            return False
        with self._lock:
            self._switch_to(fallback)
            self.camera_message = (
                f"Lost {lost['name']}, switched to {fallback['name']}."
            )
        return True

    def set_calibration(self, data: Any) -> GestureCalibration:
        with self._lock:
            calibration = parse_calibration(data, self.calibration)

            if self.calibration_path is not None:
                path = self.calibration_path
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")

                try:
                    temporary_path.write_text(
                        json.dumps(
                            calibration_fields(calibration),
                            indent=2,
                            allow_nan=False,
                        ),
                        encoding="utf-8",
                    )
                    os.replace(temporary_path, path)
                finally:
                    temporary_path.unlink(missing_ok=True)

            self.calibration = calibration
            return calibration

    def profiles(self) -> dict[str, Any]:
        with self._lock:
            entries = self.profile_store.list_profiles() if self.profile_store else []
            return {
                "profiles": [
                    {"name": p.name, "bindings": dict(p.bindings)} for p in entries
                ],
                "active": self.coordinator.profile_name,
                "state": self.coordinator.state.value,
            }

    def activate_profile(self, name: Any) -> dict[str, Any]:
        if not isinstance(name, str):
            raise TypeError("Profile name must be a string")
        with self._lock:
            profile = self.profile_store.get(name) if self.profile_store else None
            if profile is None:
                raise ValueError("Unknown or invalid profile")
            self.coordinator.apply_profile(profile)
            self.last_gesture = None
            return {
                "active": self.coordinator.profile_name,
                "state": self.coordinator.state.value,
            }

    def bindings(self) -> dict[str, str]:
        with self._lock:
            return dict(self.coordinator.gestures.gesture_bindings)

    def set_bindings(self, bindings: Any) -> dict[str, str]:
        """Validate, save, and apply bindings as a synchronized update.

        Rejected bindings preserve the previous configuration and feedback.
        Successful updates clear stale gesture feedback.
        """
        with self._lock:
            if self.bindings_path is not None:
                validated = save_bindings(self.bindings_path, bindings)
            else:
                validated = validate_gesture_bindings(bindings)

            self.coordinator.gestures.set_gesture_bindings(validated)
            self.coordinator.profile_name = None
            self.last_gesture = None

        return validated

    def reset_bindings(self) -> dict[str, str]:
        return self.set_bindings(default_bindings())

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self.coordinator.state.value,
                "camera": self.camera,
                "last_gesture": self.last_gesture,
                "presentation_error": self.coordinator.last_error,
                "camera_message": self.camera_message,
                # The camera the loop uses or is switching to, during a session.
                "camera_id": (
                    self.active_camera["id"]
                    if self.active_camera and self.camera in ("starting", "ready")
                    else None
                ),
                # A new camera is opening; the old one streams until it is.
                "camera_switching": self._switching_from is not None
                and self.camera in ("starting", "ready"),
            }


def create_app(backend: Backend) -> Flask:
    app = Flask(__name__)

    @app.before_request
    def check_request():
        if request.host.rsplit(":", 1)[0] not in ALLOWED_HOSTNAMES:
            return jsonify(error="Forbidden host"), 403
        # Requiring a JSON body makes cross-site requests need a CORS
        # preflight, which this server never approves.
        if request.method != "GET" and not request.is_json:
            return jsonify(error="Expected application/json"), 415
        return None

    @app.get("/api/session")
    def get_session():
        return jsonify(backend.status())

    @app.post("/api/session/<action>")
    def session_action(action: str):
        if action not in SESSION_ACTIONS:
            return jsonify(error=f"Unknown action {action}"), 404
        try:
            event = getattr(backend, action)()
        except InvalidTransitionError as exc:
            return jsonify(error=str(exc), **backend.status()), 409
        return jsonify(
            event={
                "type": event.type.value,
                "previous_state": event.previous_state.value,
                "new_state": event.new_state.value,
                "use_case": event.use_case,
            },
            **backend.status(),
        )

    @app.post("/api/quit")
    def quit_app():
        backend.quit()
        return jsonify(quitting=True)

    @app.get("/api/alive")
    def alive():
        """Held open by every dashboard page (server-sent events), so the app
        notices when the dashboard is closed. A connection, unlike polling,
        is not slowed down while the window is hidden behind a slideshow.
        """

        def pings():
            backend.dashboard_connected()
            try:
                # Reconnect quickly after a dropped connection.
                yield "retry: 1000\n\n"
                # Writing is how a closed connection is detected.
                while not backend.quitting:
                    yield ": ping\n\n"
                    time.sleep(1)
            finally:
                backend.dashboard_disconnected()

        return Response(
            pings(),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/api/camera")
    def camera_stream():
        """Live preview as MJPEG, which an <img> tag plays without any JS."""

        def parts():
            for frame in backend.frames():
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"

        return Response(
            parts(),
            mimetype="multipart/x-mixed-replace; boundary=frame",
            # Other sites must not embed the user's camera.
            headers={"Cross-Origin-Resource-Policy": "same-origin"},
        )

    @app.get("/api/calibration")
    def get_calibration():
        return jsonify(calibration_fields(backend.calibration))

    @app.put("/api/calibration")
    def put_calibration():
        try:
            calibration = backend.set_calibration(request.get_json())
        except CalibrationError as exc:
            return jsonify(error=str(exc)), 400
        except OSError:
            logger.exception("Failed to persist calibration settings")
            return jsonify(error="Unable to save calibration settings."), 500
        return jsonify(calibration_fields(calibration))

    @app.get("/api/profiles")
    def get_profiles():
        return jsonify(backend.profiles())

    @app.put("/api/profiles/active")
    def put_active_profile():
        data = request.get_json()
        if not isinstance(data, dict) or set(data) != {"name"}:
            return jsonify(error="Expected exactly a profile name"), 400
        try:
            return jsonify(backend.activate_profile(data["name"]))
        except ProfileChangeError as exc:
            return jsonify(error=str(exc)), 409
        except (TypeError, ValueError) as exc:
            return jsonify(error=str(exc)), 400

    def bindings_body(bindings: dict[str, str]) -> dict[str, Any]:
        return {
            "bindings": bindings,
            "bindable_commands": sorted(PROFILE_BINDABLE_COMMANDS),
            # Custom gesture names come from a trained model and are added in
            # Sprint 6; until then the swipes plus anything already bound.
            "gestures": sorted(set(BINDABLE_GESTURES) | set(bindings)),
        }

    @app.get("/api/bindings")
    def get_bindings():
        return jsonify(bindings_body(backend.bindings()))

    @app.put("/api/bindings")
    def put_bindings():
        body = request.get_json()
        try:
            bindings = backend.set_bindings(
                body.get("bindings") if isinstance(body, dict) else None
            )
        except InvalidGestureBindingError as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(bindings_body(bindings))

    @app.post("/api/bindings/reset")
    def reset_bindings():
        return jsonify(bindings_body(backend.reset_bindings()))

    @app.get("/api/cameras")
    def get_cameras():
        return jsonify(backend.cameras())

    @app.put("/api/cameras")
    def put_cameras():
        try:
            return jsonify(backend.set_camera(request.get_json()))
        except CameraError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/enrollments")
    def post_enrollment():
        data = request.get_json()
        if not isinstance(data, dict):
            return jsonify(error="Expected JSON object"), 400
        profile_id = data.get("profile_id")
        enrollment_id = data.get("enrollment_id")
        gesture_name = data.get("gesture_name")
        target_per_stage = data.get("target_per_stage", 8)
        if not isinstance(target_per_stage, int) or isinstance(target_per_stage, bool):
            return jsonify(error="target_per_stage must be an integer"), 400
        try:
            created = backend.enrollment_manager.create_session(
                profile_id=profile_id,
                enrollment_id=enrollment_id,
                gesture_name=gesture_name,
                target_per_stage=target_per_stage,
            )
            return jsonify(created), 201
        except (ValueError, TypeError) as exc:
            return jsonify(error=str(exc)), 400

    @app.get("/api/enrollments/<enrollment_id>")
    def get_enrollment(enrollment_id: str):
        try:
            status_payload = backend.enrollment_manager.get_session_status(
                enrollment_id
            )
            return jsonify(status_payload), 200
        except KeyError as exc:
            return jsonify(error=str(exc)), 404
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/enrollments/<enrollment_id>/samples")
    def post_enrollment_sample(enrollment_id: str):
        data = request.get_json()
        if not isinstance(data, dict):
            return jsonify(error="Expected JSON object"), 400
        image_base64 = data.get("image_base64")
        stage_id = data.get("stage_id")
        capture_group_id = data.get("capture_group_id")
        if (
            not isinstance(image_base64, str)
            or not isinstance(stage_id, str)
            or not isinstance(capture_group_id, str)
        ):
            return (
                jsonify(
                    error="image_base64, stage_id, and capture_group_id must be strings"
                ),
                400,
            )
        try:
            res = backend.enrollment_manager.submit_sample(
                enrollment_id=enrollment_id,
                image_base64=image_base64,
                stage_id=stage_id,
                capture_group_id=capture_group_id,
            )
            return jsonify(res), 200
        except KeyError as exc:
            return jsonify(error=str(exc)), 404
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/enrollments/<enrollment_id>/complete")
    def post_complete_enrollment(enrollment_id: str):
        data = request.get_json(silent=True)
        prev_manifest = (
            data.get("previous_manifest") if isinstance(data, dict) else None
        )
        try:
            res = backend.enrollment_manager.complete_enrollment(
                enrollment_id=enrollment_id,
                previous_manifest=prev_manifest,
            )
            return jsonify(res), 200
        except KeyError as exc:
            return jsonify(error=str(exc)), 404
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/enrollments/<enrollment_id>/cancel")
    def post_cancel_enrollment(enrollment_id: str):
        try:
            res = backend.enrollment_manager.cancel_enrollment(
                enrollment_id=enrollment_id
            )
            return jsonify(res), 200
        except KeyError as exc:
            return jsonify(error=str(exc)), 404
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/training/jobs")
    def post_training_job():
        data = request.get_json()
        if not isinstance(data, dict):
            return jsonify(error="Expected JSON object"), 400
        profile_id = data.get("profile_id")
        dataset_dir = data.get("dataset_dir")
        export_dir = data.get("export_dir")
        job_id = data.get("job_id")
        manifest_path = data.get("manifest_path")
        run_async = data.get("run_async", True)
        if (
            not isinstance(profile_id, str)
            or not isinstance(dataset_dir, str)
            or not isinstance(export_dir, str)
        ):
            return (
                jsonify(
                    error="profile_id, dataset_dir, and export_dir must be strings"
                ),
                400,
            )
        if not isinstance(run_async, bool):
            return jsonify(error="run_async must be a boolean"), 400
        try:
            job_record = backend.training_job_manager.submit_job(
                profile_id=profile_id,
                dataset_dir=dataset_dir,
                export_dir=export_dir,
                job_id=job_id if isinstance(job_id, str) else None,
                manifest_path=manifest_path if isinstance(manifest_path, str) else None,
                run_async=run_async,
            )
            with backend._lock:
                backend.training_jobs[job_record["training_job_id"]] = job_record
            return jsonify(job_record), 202 if run_async else 200
        except (ValueError, TypeError) as exc:
            return jsonify(error=str(exc)), 400

    @app.get("/api/training/jobs/<job_id>")
    def get_training_job(job_id: str):
        try:
            record = backend.training_job_manager.get_job(job_id)
            return jsonify(record), 200
        except KeyError as exc:
            return jsonify(error=str(exc)), 404

    @app.post("/api/training/jobs/<job_id>/cancel")
    def post_cancel_training_job(job_id: str):
        try:
            record = backend.training_job_manager.cancel_job(job_id)
            return jsonify(record), 200
        except KeyError as exc:
            return jsonify(error=str(exc)), 404
        except ValueError as exc:
            return jsonify(error=str(exc)), 409

    return app


def serve_in_background(backend: Backend, port: int = API_PORT) -> threading.Thread:
    app = create_app(backend)
    thread = threading.Thread(
        target=app.run,
        kwargs={"host": API_HOST, "port": port, "use_reloader": False},
        daemon=True,
    )
    thread.start()
    return thread
