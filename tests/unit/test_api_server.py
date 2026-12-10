"""Dashboard HTTP API over a real SessionCoordinator with a fake adapter."""

import base64
import io
import json
import time
from pathlib import Path

from PIL import Image

from slidekick.api_server import Backend, create_app
from slidekick.enrollment_manager import EnrollmentManager
from slidekick.gesture_command_controller import GestureCommandController
from slidekick.gesture_enrollment import EnrollmentSession
from slidekick.session_coordinator import SessionCoordinator
from slidekick.training_job_client import TrainingJobClient

CALIBRATION = {
    "min_displacement": 0.12,
    "max_swipe_duration": 2.0,
    "confidence_threshold": 0.6,
    "swipe_cooldown": 1.0,
}


class Adapter:
    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []

    def next_slide(self):
        self.calls.append("next")
        return self.ok

    def previous_slide(self):
        self.calls.append("previous")
        return self.ok

    pause_presentation = resume_presentation = previous_slide


def make_client(tmp_path, adapter=None):
    adapter = adapter or Adapter()
    coordinator = SessionCoordinator(gestures=GestureCommandController(adapter))
    backend = Backend(coordinator, calibration_path=tmp_path / "calibration.json")
    return create_app(backend).test_client(), backend, adapter


def post(client, path, body=None, **kwargs):
    return client.post(path, json=body or {}, **kwargs)


def swipe(backend, confidence=0.9):
    return backend.handle_event(
        {"event_type": "gesture", "gesture": "swipe_right", "confidence": confidence}
    )


def test_session_lifecycle_and_gestures(tmp_path):
    client, backend, adapter = make_client(tmp_path)
    assert client.get("/api/session").json == {
        "state": "idle",
        "camera": "off",
        "last_gesture": None,
        "presentation_error": None,
        "camera_message": None,
        "camera_id": None,
        "camera_switching": False,
    }

    res = post(client, "/api/session/start")
    assert res.status_code == 200
    assert res.json["event"] == {
        "type": "session_started",
        "previous_state": "idle",
        "new_state": "running",
        "use_case": "UC10",
    }

    assert swipe(backend)
    assert client.get("/api/session").json["last_gesture"] == {
        "id": 1,
        "gesture": "next",
        "confidence": 0.9,
    }

    # Pausing clears the gesture and stops commands.
    post(client, "/api/session/pause")
    assert client.get("/api/session").json["last_gesture"] is None
    assert not swipe(backend)

    # Paused -> ended is not allowed.
    res = post(client, "/api/session/end")
    assert res.status_code == 409
    assert res.json["state"] == "paused"

    assert post(client, "/api/session/bogus").status_code == 404
    assert adapter.calls == ["next"]


def test_failed_keystroke_is_reported_not_raised(tmp_path):
    client, backend, _ = make_client(tmp_path, Adapter(ok=False))
    post(client, "/api/session/start")
    assert swipe(backend) is False
    assert client.get("/api/session").json["presentation_error"]


def test_rejects_cross_site_and_foreign_host_requests(tmp_path):
    client, backend, _ = make_client(tmp_path)
    # A plain form/text POST (no CORS preflight) must not change state.
    res = client.post("/api/session/start", data="x", content_type="text/plain")
    assert res.status_code == 415
    res = post(client, "/api/session/start", headers={"Host": "evil.example:5001"})
    assert res.status_code == 403
    assert backend.state.value == "idle"


def test_calibration_round_trip_and_persistence(tmp_path):
    client, backend, _ = make_client(tmp_path)
    assert client.put("/api/calibration", json=CALIBRATION).json == CALIBRATION
    assert backend.calibration.min_displacement == 0.12
    assert json.loads((tmp_path / "calibration.json").read_text()) == CALIBRATION

    # A restarted backend loads the saved file.
    _, restarted, _ = make_client(tmp_path)
    assert restarted.calibration.swipe_cooldown == 1.0


def test_calibration_validation(tmp_path):
    client, backend, _ = make_client(tmp_path)
    bad = [
        {**CALIBRATION, "swipe_cooldown": -1},
        {**CALIBRATION, "swipe_cooldown": True},
        {**CALIBRATION, "stationary_threshold": 0.1},
        {"min_displacement": 0.1},
        # Must stay below ideal_displacement (0.20).
        {**CALIBRATION, "min_displacement": 0.2},
    ]
    for body in bad:
        assert client.put("/api/calibration", json=body).status_code == 400, body
    assert backend.calibration.min_displacement == 0.10
    assert not (tmp_path / "calibration.json").exists()


def test_camera_follows_the_session(tmp_path):
    client, backend, _ = make_client(tmp_path)
    assert not backend._started.is_set()

    # Starting a session asks for the camera.
    post(client, "/api/session/start")
    assert backend._started.is_set()
    assert backend.camera == "starting"
    assert not backend.should_stop_camera()
    backend.camera_ready()

    # Ending it stops the camera loop, which reports back.
    post(client, "/api/session/end")
    assert backend.should_stop_camera()
    backend.camera_stopped()
    assert backend.camera == "off"
    assert not backend._started.is_set()


def test_camera_failure_or_closed_window_ends_the_session(tmp_path):
    client, backend, _ = make_client(tmp_path)

    # Camera never became ready.
    post(client, "/api/session/start")
    backend.camera_stopped()
    assert client.get("/api/session").json["camera"] == "error"
    assert backend.state.value == "ended"

    # Camera window closed while paused. A new start clears the old error.
    post(client, "/api/session/start")
    assert backend.camera == "starting"
    backend.camera_ready()
    post(client, "/api/session/pause")
    backend.camera_stopped()
    assert backend.camera == "off"
    assert backend.state.value == "ended"


def test_camera_stream_serves_frames_and_ends_when_the_camera_stops(tmp_path):
    client, backend, _ = make_client(tmp_path)
    backend.set_frame(b"JPEG1")

    res = client.get("/api/camera")
    assert res.mimetype == "multipart/x-mixed-replace"
    assert res.headers["Cross-Origin-Resource-Policy"] == "same-origin"

    frames = backend.frames(timeout=0.05)
    assert next(frames) == b"JPEG1"
    backend.set_frame(b"JPEG2")
    assert next(frames) == b"JPEG2"
    # No new frame: the stream ends instead of repeating the old one.
    assert list(frames) == []

    # A stopped camera leaves no stale frame for the next session's stream.
    backend.camera_stopped()
    assert list(backend.frames(timeout=0.05)) == []


def test_quit_stops_the_camera_and_wakes_an_idle_app(tmp_path):
    client, backend, _ = make_client(tmp_path)

    # Cross-site requests cannot quit the app.
    res = client.post("/api/quit", data="x", content_type="text/plain")
    assert res.status_code == 415
    assert not backend.quitting

    post(client, "/api/session/start")
    backend.camera_ready()
    backend._started.clear()  # as if the app loop were idle
    assert post(client, "/api/quit").json == {"quitting": True}
    assert backend.should_stop_camera()
    assert backend._started.is_set()

    # The camera loop exits and ends the live session on the way out.
    backend.camera_stopped()
    assert backend.state.value == "ended"


def test_closing_the_dashboard_window_quits_but_a_reload_does_not(tmp_path):
    _, backend, _ = make_client(tmp_path)
    backend.quit_when_dashboard_closes = True

    # Reload: the old page goes, a new one connects within the grace period.
    backend.dashboard_connected()
    backend.dashboard_disconnected(grace=0.05)
    backend.dashboard_connected()
    time.sleep(0.15)
    assert not backend.quitting

    # Closed: nothing reconnects.
    backend.dashboard_disconnected(grace=0.05)
    time.sleep(0.15)
    assert backend.quitting


def test_a_browser_tab_closing_never_quits(tmp_path):
    _, backend, _ = make_client(tmp_path)  # quit_when_dashboard_closes off
    backend.dashboard_connected()
    backend.dashboard_disconnected(grace=0.01)
    time.sleep(0.1)
    assert not backend.quitting


def test_alive_stream_counts_the_dashboard_while_connected(tmp_path):
    client, backend, _ = make_client(tmp_path)
    res = client.get("/api/alive", buffered=False)
    assert res.mimetype == "text/event-stream"
    chunks = iter(res.response)
    assert next(chunks) == b"retry: 1000\n\n"
    assert backend._dashboards == 1
    res.close()  # the browser went away
    assert backend._dashboards == 0


def make_bindings_client(tmp_path, adapter=None):
    adapter = adapter or Adapter()
    coordinator = SessionCoordinator(gestures=GestureCommandController(adapter))
    path = tmp_path / "gesture_bindings.json"
    backend = Backend(coordinator, bindings_path=path)
    return create_app(backend).test_client(), backend, adapter, path


def put(client, path, body=None, **kwargs):
    return client.put(path, json=body or {}, **kwargs)


SWAPPED = {"swipe_right": "previous", "swipe_left": "next"}


def test_bindings_start_with_the_defaults_and_never_offer_end(tmp_path):
    client, _, _, _ = make_bindings_client(tmp_path)

    body = client.get("/api/bindings").json
    assert body["bindings"] == {"swipe_right": "next", "swipe_left": "previous"}
    assert body["bindable_commands"] == ["next", "pause", "previous", "resume"]
    assert body["gestures"] == ["swipe_left", "swipe_right"]


def test_changed_binding_applies_to_the_next_gesture_and_is_saved(tmp_path):
    client, backend, adapter, path = make_bindings_client(tmp_path)

    res = put(client, "/api/bindings", {"bindings": SWAPPED})
    assert res.status_code == 200
    assert res.json["bindings"] == SWAPPED
    assert json.loads(path.read_text())["bindings"] == SWAPPED

    post(client, "/api/session/start")
    assert swipe(backend)
    assert adapter.calls == ["previous"]


def test_rejected_bindings_change_nothing(tmp_path):
    client, backend, adapter, path = make_bindings_client(tmp_path)

    res = put(client, "/api/bindings", {"bindings": {"swipe_right": "end"}})
    assert res.status_code == 400
    assert "not a bindable command" in res.json["error"]
    assert not path.exists()

    post(client, "/api/session/start")
    assert swipe(backend)
    assert adapter.calls == ["next"]


def test_malformed_bindings_body_is_rejected(tmp_path):
    client, _, _, _ = make_bindings_client(tmp_path)

    assert put(client, "/api/bindings", {"wrong": "shape"}).status_code == 400
    assert put(client, "/api/bindings", {"bindings": "next"}).status_code == 400
    # Writes still need JSON, like every other endpoint.
    res = client.put("/api/bindings", data="x", content_type="text/plain")
    assert res.status_code == 415


def test_reset_restores_the_default_bindings(tmp_path):
    client, _, _, path = make_bindings_client(tmp_path)
    put(client, "/api/bindings", {"bindings": SWAPPED})

    res = post(client, "/api/bindings/reset")
    assert res.status_code == 200
    assert res.json["bindings"] == {"swipe_right": "next", "swipe_left": "previous"}
    assert json.loads(path.read_text())["bindings"] == res.json["bindings"]


def test_saved_bindings_are_loaded_when_slidekick_starts(tmp_path):
    client, _, _, _ = make_bindings_client(tmp_path)
    put(client, "/api/bindings", {"bindings": SWAPPED})

    # A new backend, as after restarting SlideKick, reads the saved file.
    restarted, backend, adapter, _ = make_bindings_client(tmp_path)
    assert restarted.get("/api/bindings").json["bindings"] == SWAPPED
    post(restarted, "/api/session/start")
    assert swipe(backend)
    assert adapter.calls == ["previous"]


def _jpeg_b64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), color=(10, 120, 220)).save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _make_enrollment_client(tmp_path: Path):
    coordinator = SessionCoordinator(gestures=GestureCommandController(Adapter()))
    manager = EnrollmentManager(tmp_path / "enrollments")
    client_obj = TrainingJobClient()
    backend = Backend(
        coordinator=coordinator,
        calibration_path=tmp_path / "calibration.json",
        enrollment_manager=manager,
        training_job_client=client_obj,
    )
    app = create_app(backend)
    app.config["TESTING"] = True
    return app.test_client(), backend


def test_http_enrollment_lifecycle_and_manifest_export(tmp_path: Path):
    client, _ = _make_enrollment_client(tmp_path)

    res = post(
        client,
        "/api/enrollments",
        {
            "profile_id": "profile_1",
            "enrollment_id": "enroll_http_1",
            "gesture_name": "peace_sign",
            "target_per_stage": 1,
        },
    )
    assert res.status_code == 201

    img = _jpeg_b64()
    for idx, stage in enumerate(EnrollmentSession.STAGES):
        s_res = post(
            client,
            "/api/enrollments/enroll_http_1/samples",
            {
                "image_base64": img,
                "stage_id": stage,
                "capture_group_id": f"grp_{idx}",
            },
        )
        assert s_res.status_code == 200

    status_res = client.get("/api/enrollments/enroll_http_1")
    assert status_res.status_code == 200
    assert status_res.json["total_samples"] == 8

    done_res = post(
        client,
        "/api/enrollments/enroll_http_1/complete",
        {},
    )
    assert done_res.status_code == 200
    assert Path(done_res.json["manifest_file"]).exists()


def test_http_training_job_submission_and_lookup(tmp_path: Path, monkeypatch):
    client, backend = _make_enrollment_client(tmp_path)

    dataset_dir = tmp_path / "dataset"
    dataset_dir.mkdir()
    export_dir = tmp_path / "export"

    monkeypatch.setattr(
        backend.training_job_manager._client,
        "run_local_training_job",
        lambda **kwargs: {
            "status": "success",
            "outcome": "ready",
            "training_job_id": kwargs.get("job_id") or "job_http_1",
            "profile_id": kwargs["profile_id"],
            "artifact_ref": str(export_dir / "gesture_recognizer.task"),
        },
    )

    res = post(
        client,
        "/api/training/jobs",
        {
            "profile_id": "profile_1",
            "dataset_dir": str(dataset_dir),
            "export_dir": str(export_dir),
            "job_id": "job_http_1",
        },
    )
    assert res.status_code == 202
    assert res.json["training_job_id"] == "job_http_1"

    get_res = client.get("/api/training/jobs/job_http_1")
    assert get_res.status_code == 200


def test_calibration_rejects_non_finite_and_oversized_values(tmp_path):
    client, backend, _ = make_client(tmp_path)
    original = backend.calibration

    cases = [
        ("swipe_cooldown", float("nan")),
        ("swipe_cooldown", float("inf")),
        ("swipe_cooldown", float("-inf")),
        ("max_swipe_duration", float("inf")),
        ("confidence_threshold", float("nan")),
        ("swipe_cooldown", 10**400),
    ]

    for field, value in cases:
        response = client.put(
            "/api/calibration",
            json={**CALIBRATION, field: value},
        )

        assert response.status_code == 400
        assert "error" in response.json
        assert backend.calibration == original
        assert not (tmp_path / "calibration.json").exists()


def test_calibration_storage_failure_preserves_existing_settings(tmp_path, monkeypatch):
    client, backend, _ = make_client(tmp_path)
    saved_file = tmp_path / "calibration.json"

    response = client.put("/api/calibration", json=CALIBRATION)
    assert response.status_code == 200

    original_file = saved_file.read_bytes()
    original_memory = backend.calibration

    def fail_replace(*args, **kwargs):
        raise OSError("Simulated storage failure")

    monkeypatch.setattr("slidekick.api_server.os.replace", fail_replace)

    response = client.put(
        "/api/calibration",
        json={**CALIBRATION, "confidence_threshold": 0.75},
    )

    assert response.status_code == 500
    assert response.json == {"error": "Unable to save calibration settings."}
    assert saved_file.read_bytes() == original_file
    assert backend.calibration == original_memory
    assert client.get("/api/calibration").json == CALIBRATION
    assert not list(tmp_path.glob("*.tmp"))


def test_calibration_concurrent_updates_remain_consistent(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    client, backend, _ = make_client(tmp_path)
    app = create_app(backend)

    settings = [
        {**CALIBRATION, "confidence_threshold": (50 + i) / 100} for i in range(20)
    ]

    def update_calibration(data):
        with app.test_client() as worker:
            response = worker.put("/api/calibration", json=data)
            return response.status_code, response.json

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(update_calibration, settings))

    assert all(status == 200 for status, _ in results)

    for (_, body), expected in zip(results, settings):
        assert body == expected

    saved = json.loads((tmp_path / "calibration.json").read_text(encoding="utf-8"))

    assert saved == client.get("/api/calibration").json
    assert saved in settings
    assert not list(tmp_path.glob("*.tmp"))

    restarted_client, _, _ = make_client(tmp_path)
    assert restarted_client.get("/api/calibration").json == saved


def test_binding_update_clears_stale_gesture_feedback(tmp_path):
    client, backend, adapter, path = make_bindings_client(tmp_path)

    assert post(client, "/api/session/start").status_code == 200
    assert swipe(backend)
    assert client.get("/api/session").json["last_gesture"]["gesture"] == "next"

    response = put(client, "/api/bindings", {"bindings": SWAPPED})

    assert response.status_code == 200
    assert client.get("/api/session").json["last_gesture"] is None
    assert json.loads(path.read_text())["bindings"] == SWAPPED

    assert swipe(backend)
    assert adapter.calls == ["next", "previous"]
    assert client.get("/api/session").json["last_gesture"]["gesture"] == "previous"


def test_binding_reset_clears_stale_gesture_feedback(tmp_path):
    client, backend, adapter, path = make_bindings_client(tmp_path)

    assert put(client, "/api/bindings", {"bindings": SWAPPED}).status_code == 200
    assert post(client, "/api/session/start").status_code == 200
    assert swipe(backend)
    assert client.get("/api/session").json["last_gesture"]["gesture"] == "previous"

    response = post(client, "/api/bindings/reset")

    assert response.status_code == 200
    assert client.get("/api/session").json["last_gesture"] is None
    assert json.loads(path.read_text())["bindings"] == response.json["bindings"]

    assert swipe(backend)
    assert adapter.calls == ["previous", "next"]


def test_invalid_binding_update_preserves_active_configuration(tmp_path):
    client, backend, adapter, path = make_bindings_client(tmp_path)

    assert put(client, "/api/bindings", {"bindings": SWAPPED}).status_code == 200
    assert post(client, "/api/session/start").status_code == 200
    assert swipe(backend)

    previous_feedback = client.get("/api/session").json["last_gesture"]
    previous_file = path.read_bytes()

    response = put(
        client,
        "/api/bindings",
        {"bindings": {"swipe_right": "end"}},
    )

    assert response.status_code == 400
    assert client.get("/api/bindings").json["bindings"] == SWAPPED
    assert client.get("/api/session").json["last_gesture"] == previous_feedback
    assert path.read_bytes() == previous_file

    assert swipe(backend)
    assert adapter.calls == ["previous", "previous"]


def test_calibration_recovers_from_corrupted_configuration(tmp_path):
    defaults = {
        "min_displacement": 0.1,
        "max_swipe_duration": 1.75,
        "confidence_threshold": 0.55,
        "swipe_cooldown": 1.5,
    }

    cases = [
        ("Missing file", None),
        ("Empty file", ""),
        ("Malformed JSON", '{"invalid":'),
        ("Missing fields", '{"swipe_cooldown": 1.5}'),
        ("Invalid range", json.dumps({**CALIBRATION, "swipe_cooldown": -1})),
        ("NaN", json.dumps({**CALIBRATION, "swipe_cooldown": float("nan")})),
        ("Infinity", json.dumps({**CALIBRATION, "swipe_cooldown": float("inf")})),
        ("Invalid type", json.dumps({**CALIBRATION, "swipe_cooldown": "invalid"})),
        ("Invalid UTF-8", b"\xff\xfe\xff"),
        ("Oversized integer", json.dumps({**CALIBRATION, "swipe_cooldown": 10**400})),
    ]

    for index, (name, content) in enumerate(cases):
        case_path = tmp_path / str(index)
        case_path.mkdir()
        saved_file = case_path / "calibration.json"

        if isinstance(content, bytes):
            saved_file.write_bytes(content)
        elif content is not None:
            saved_file.write_text(content, encoding="utf-8")

        client, _, _ = make_client(case_path)
        response = client.get("/api/calibration")

        assert response.status_code == 200, name
        assert response.json == defaults, name

        # Verify that valid settings can be saved after recovery.
        response = client.put("/api/calibration", json=CALIBRATION)

        assert response.status_code == 200, name
        assert json.loads(saved_file.read_text(encoding="utf-8")) == CALIBRATION, name

        restarted_client, _, _ = make_client(case_path)
        assert restarted_client.get("/api/calibration").json == CALIBRATION, name
