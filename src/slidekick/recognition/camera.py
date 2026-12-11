"""SlideKick webcam capture, hand tracking, and recognition event processing.

Responsibilities:
- Initialize the webcam and MediaPipe Gesture Recognizer.
- Convert camera frames into the format expected by MediaPipe.
- Draw detected hand landmarks and recognition diagnostics.
- Forward detected hands to the swipe recognition subsystem.
- Emit standardized recognition events to the application.
- Support manual recognition sample recording for evaluation.
"""

# ============================================================
# 1. IMPORTS
# ============================================================

import json
import subprocess  # nosec B404
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import cv2  # OpenCV for webcam capture and frame processing
import mediapipe as mp  # MediaPipe for hand detection and tracking

from ..config import ROOT, load_settings
from .events import create_gesture_event, create_landmark_event
from .gesture_arbitration import (
    GestureArbitrationState,
    SwipeStaticArbitrationState,
    arbitrate_static_gesture,
)
from .sample_recorder import SampleRecorder
from .static_gesture_recognizer import (
    StaticGestureState,
    get_static_gesture_candidate,
)
from .swipe_recognizer import (
    GestureCalibration,
    GestureRecognitionState,
    detect_swipe,
)

# ============================================================
# 2. CAMERA AND RECOGNITION CONFIGURATION
# ============================================================

# Bundled recovery model used if the configured gesture model cannot load.
FALLBACK_MODEL_PATH = ROOT / "models" / "gesture_recognizer.task"

# Initial dimensions of the SlideKick camera preview window.
WINDOW_WIDTH = 960
WINDOW_HEIGHT = 540

# Requested webcam capture resolution and frame rate.
CAMERA_CAPTURE_WIDTH = 1280
CAMERA_CAPTURE_HEIGHT = 720
CAMERA_CAPTURE_FPS = 30

# Maximum number of consecutive failed frame reads before exiting.
MAX_FAILED_READS = 30

# How long a camera switch waits for the new camera's first frame. The old
# camera keeps streaming meanwhile, so the preview never freezes.
SWAP_FRAME_TIMEOUT = 2.5

# Number of missed hand-detection frames tolerated before
# clearing old movement history to avoid stale swipe data.
HAND_LOSS_GRACE_FRAMES = 8

# Maximum number of hand positions stored for swipe recognition.
POSITION_HISTORY_SIZE = 240

# MediaPipe's hand detection and tracking confidence thresholds.
HAND_DETECTION_CONFIDENCE = 0.40
HAND_PRESENCE_CONFIDENCE = 0.40
HAND_TRACKING_CONFIDENCE = 0.40


# ============================================================
# 3. HAND SKELETON CONFIGURATION
# ============================================================

# Landmark pairs that form the hand skeleton.
# Each number corresponds to a MediaPipe hand landmark index.
HAND_CONNECTIONS = [
    # Thumb
    (0, 1),
    (1, 2),
    (2, 3),
    (3, 4),
    # Index finger
    (0, 5),
    (5, 6),
    (6, 7),
    (7, 8),
    # Middle finger
    (5, 9),
    (9, 10),
    (10, 11),
    (11, 12),
    # Ring finger
    (9, 13),
    (13, 14),
    (14, 15),
    (15, 16),
    # Pinky
    (13, 17),
    (17, 18),
    (18, 19),
    (19, 20),
    # Bottom of palm
    (0, 17),
]


# ============================================================
# 4. CAMERA AND MEDIAPIPE INITIALIZATION
# ============================================================


def create_camera_window():
    """Create the resizable SlideKick camera preview window."""

    window_name = "SlideKick Camera"

    # Create a normal resizable window.
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)

    # Set the initial window size.
    cv2.resizeWindow(window_name, WINDOW_WIDTH, WINDOW_HEIGHT)

    return window_name


# OpenCV capture backend for each SLIDEKICK_CAMERA_BACKEND value.
CAPTURE_BACKENDS = {
    "avfoundation": cv2.CAP_AVFOUNDATION,
    "msmf": cv2.CAP_MSMF,
    "dshow": cv2.CAP_DSHOW,
    "v4l2": cv2.CAP_V4L2,
    "any": cv2.CAP_ANY,
}


def list_cameras():
    """The cameras OpenCV can open, as dicts with id (stable across reconnects),
    name, index (OpenCV's number for it) and avoid (a phone or virtual camera,
    only chosen by default when there is nothing else).

    macOS and Windows list their devices. Elsewhere, or if listing fails, there
    is one entry: the camera chosen by SLIDEKICK_CAMERA_INDEX.
    """
    settings = load_settings()
    default = {
        "id": "default",
        "name": "Default camera",
        "index": settings.camera_index,
        "avoid": False,
    }
    try:
        if sys.platform == "darwin":
            return macos_cameras() or [default]
        if sys.platform == "win32":
            return windows_cameras(settings.camera_backend) or [default]
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
        ImportError,
    ):
        pass
    return [default]


def macos_cameras():
    """Cameras from system_profiler, which is built into macOS."""
    # Fixed argument list, no shell, no user input.
    output = subprocess.run(  # nosec B603 B607
        ["system_profiler", "SPCameraDataType", "-json"],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    ).stdout
    devices = json.loads(output)["SPCameraDataType"]
    # OpenCV's AVFoundation backend numbers cameras sorted by unique ID
    # (cv2_enumerate_cameras relies on the same order).
    devices = sorted(devices, key=lambda d: d["spcamera_unique-id"])
    return [
        {
            "id": device["spcamera_unique-id"],
            "name": device["_name"],
            "index": index,
            # Continuity Camera reports the iPhone model, like "iPhone16,2".
            "avoid": device.get("spcamera_model-id", "").startswith("iPhone"),
        }
        for index, device in enumerate(devices)
    ]


def windows_cameras(backend):
    """Cameras from cv2_enumerate_cameras, numbered by the same Windows camera
    API that open_camera uses ("any" makes OpenCV try Media Foundation first).
    """
    from cv2_enumerate_cameras import enumerate_cameras

    api = cv2.CAP_DSHOW if backend == "dshow" else cv2.CAP_MSMF
    return [
        {
            # The device path survives replugging; the index does not.
            "id": camera.path or camera.name,
            "name": camera.name,
            "index": camera.index,
            # ponytail: no USB vendor ID means a virtual camera (OBS, Phone
            # Link, Teams), but also some built-in laptop cameras that aren't
            # on USB. Those only lose to a USB camera; match names if that
            # picks the wrong default in practice.
            "avoid": camera.vid is None,
        }
        for camera in enumerate_cameras(api)
    ]


def resolve_camera(cameras, camera_id):
    """The camera with camera_id, else the first one not to avoid, else the
    first one. None when there are no cameras.
    """
    for camera in cameras:
        if camera["id"] == camera_id:
            return camera
    return next((c for c in cameras if not c["avoid"]), cameras[0] if cameras else None)


def open_camera(index):
    """Open a capture device with the configured backend and resolution."""
    camera = cv2.VideoCapture(index, CAPTURE_BACKENDS[load_settings().camera_backend])
    camera.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_CAPTURE_WIDTH)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_CAPTURE_HEIGHT)
    camera.set(cv2.CAP_PROP_FPS, CAMERA_CAPTURE_FPS)
    return camera


def has_frame(camera, timeout=SWAP_FRAME_TIMEOUT):
    """True once camera delivers a frame. An iPhone opens at once but can
    take a few seconds to send its first frame.
    """
    deadline = time.monotonic() + timeout
    while camera.isOpened() and time.monotonic() < deadline:
        if camera.read()[0]:
            return True
        time.sleep(0.03)
    return False


def open_with_frame(index, open_camera=open_camera, timeout=SWAP_FRAME_TIMEOUT):
    """Open camera index and wait for its first frame. Returns the camera, or
    None (already released) if no frame came within timeout. Runs on a helper
    thread, so the camera in use keeps streaming while this waits.
    """
    started = time.monotonic()
    camera = open_camera(index)
    if has_frame(camera, timeout):
        print(f"Camera switched in {time.monotonic() - started:.1f}s")
        return camera
    camera.release()
    print(f"Camera switch failed after {time.monotonic() - started:.1f}s")
    return None


def create_recognizer_options(model_path: str | None = None):
    """Configure the MediaPipe Gesture Recognizer."""

    # VIDEO mode allows MediaPipe to track hands across
    # consecutive frames rather than processing isolated images.
    options = mp.tasks.vision.GestureRecognizerOptions(
        base_options=mp.tasks.BaseOptions(
            model_asset_path=str(load_settings().model_path)
            if model_path is None
            else model_path,
        ),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        num_hands=1,
        min_hand_detection_confidence=HAND_DETECTION_CONFIDENCE,
        min_hand_presence_confidence=HAND_PRESENCE_CONFIDENCE,
        min_tracking_confidence=HAND_TRACKING_CONFIDENCE,
    )

    return options


def create_runtime_recognizer():
    """Prefer the configured model and recover with the bundled default model."""
    try:
        return mp.tasks.vision.GestureRecognizer.create_from_options(
            create_recognizer_options()
        )
    except (OSError, RuntimeError, ValueError) as exc:
        print(
            f"Warning: Custom gesture model unavailable ({exc}). "
            "Falling back to the default model."
        )

    try:
        return mp.tasks.vision.GestureRecognizer.create_from_options(
            create_recognizer_options(str(FALLBACK_MODEL_PATH))
        )
    except (OSError, RuntimeError, ValueError) as exc:
        raise RuntimeError(f"Could not initialize gesture recognizer: {exc}") from exc


def convert_frame_to_mediapipe(frame):
    """Mirror and convert an OpenCV frame into a MediaPipe image."""

    # Mirror the image so the preview behaves like a normal webcam.
    frame = cv2.flip(frame, 1)

    # Convert OpenCV frames from BGR to RGB for MediaPipe.
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    # Wrap the RGB frame in MediaPipe's image representation.
    mp_image = mp.Image(
        image_format=mp.ImageFormat.SRGB,
        data=rgb_frame,
    )

    return frame, mp_image


# ============================================================
# 5. HAND LANDMARK EXTRACTION AND DRAWING
# ============================================================


def get_landmark_points(hand_landmarks, frame):
    """Convert normalized hand landmarks into pixel coordinates."""

    # Get frame dimensions for normalized-to-pixel conversion.
    frame_height, frame_width, _ = frame.shape

    # Stores the pixel coordinates for each detected hand landmark.
    landmark_points = []

    for landmark in hand_landmarks:
        # Convert normalized X and Y coordinates into pixels.
        x = int(landmark.x * frame_width)
        y = int(landmark.y * frame_height)

        # Store each landmark's pixel coordinates.
        landmark_points.append((x, y))

    return landmark_points


def draw_hand_skeleton(frame, landmark_points):
    """Draw landmark connections and points onto a camera frame."""

    # Defines how the hand skeleton lines will be drawn.
    line_color = (255, 255, 255)
    line_thickness = 2

    # Draw lines between connected hand landmarks.
    for start_index, end_index in HAND_CONNECTIONS:
        start_point = landmark_points[start_index]
        end_point = landmark_points[end_index]

        cv2.line(
            frame,
            start_point,
            end_point,
            line_color,
            line_thickness,
        )

    # Defines how each landmark point will be drawn.
    circle_radius = 5
    circle_color = (0, 255, 0)
    circle_thickness = -1

    # Draw each landmark point over the hand skeleton.
    for point in landmark_points:
        cv2.circle(
            frame,
            point,
            circle_radius,
            circle_color,
            circle_thickness,
        )


# ============================================================
# 6. RECOGNITION DIAGNOSTIC DISPLAY
# ============================================================


def draw_recognition_diagnostic(
    frame,
    gesture_name,
    confidence,
    recognition_enabled=True,
):
    """Display recognition status and the latest swipe prediction."""

    # Determine whether recognition is currently enabled.
    status = "ON" if recognition_enabled else "OFF"

    # Text placement inside the camera preview.
    text_x = 20
    recognition_text_y = 30
    gesture_text_y = 60
    confidence_text_y = 90

    # Shared formatting for all diagnostic labels.
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.7
    text_color = (255, 255, 255)
    text_thickness = 2

    # Display recognition status.
    cv2.putText(
        frame,
        f"Recognition: {status}",
        (text_x, recognition_text_y),
        font,
        font_scale,
        text_color,
        text_thickness,
    )

    # Display the most recently recognized gesture.
    cv2.putText(
        frame,
        f"Gesture: {gesture_name}",
        (text_x, gesture_text_y),
        font,
        font_scale,
        text_color,
        text_thickness,
    )

    # Display the confidence of the most recent gesture.
    cv2.putText(
        frame,
        f"Confidence: {confidence:.2f}",
        (text_x, confidence_text_y),
        font,
        font_scale,
        text_color,
        text_thickness,
    )


# ============================================================
# 7. HAND DETECTION AND GESTURE PROCESSING
# ============================================================


def process_hand_detection(
    result,
    frame,
    position_history,
    gesture_state: GestureRecognitionState,
    missed_hand_frames,
    calibration: GestureCalibration | None = None,
):
    """Process tracked hands and return standardized recognition events.

    Calibration is optional. When omitted, detect_swipe uses the
    tested default GestureCalibration settings.

    Gesture lifecycle state is preserved across missed frames so
    temporary tracking loss cannot automatically re-arm a gesture.
    """

    # Stores standardized recognition events generated during the current frame.
    gesture_event = None
    landmark_event = None

    # Check whether MediaPipe detected any hand landmarks.
    if result.hand_landmarks:
        # A hand was found, so reset the missed-frame counter.
        missed_hand_frames = 0

        # Get the 21 landmarks from the first detected hand.
        hand_landmarks = result.hand_landmarks[0]

        # Record the current monotonic time for recognition.
        current_time = time.monotonic()

        # Create a standardized SlideKick hand landmark event.
        landmark_event = create_landmark_event(
            hand_landmarks,
            current_time,
        )

        # Detect a swipe using the current gesture lifecycle state.
        # The optional calibration controls recognition thresholds.
        gesture_event = detect_swipe(
            hand_landmarks,
            position_history,
            gesture_state,
            current_time,
            calibration=calibration,
        )

        # Convert the detected landmarks into pixel coordinates.
        landmark_points = get_landmark_points(
            hand_landmarks,
            frame,
        )

        # Draw the hand skeleton onto the camera frame.
        draw_hand_skeleton(frame, landmark_points)

    else:
        # Increment the number of consecutive frames without a hand.
        missed_hand_frames += 1

        # Clear stale position history after prolonged tracking loss.
        if missed_hand_frames >= HAND_LOSS_GRACE_FRAMES:
            position_history.clear()

            # Do not reset gesture_state here.
            # Recognition must still satisfy its re-arming conditions.

    return gesture_event, landmark_event, missed_hand_frames


# ============================================================
# 8. WINDOW AND EVENT UTILITIES
# ============================================================


def close_camera_windows():
    """Close the preview window and wait until it is really gone."""

    cv2.destroyAllWindows()

    # On macOS the window only disappears once the GUI event loop runs again,
    # and this process may now sit idle until the next session. Measured:
    # 5 x 1 ms is not enough, 30 x 10 ms is.
    for _ in range(30):
        cv2.waitKey(10)


def should_close_window(window_name, key):
    """Check whether the user requested to close the camera."""

    # Press Q to close the camera.
    if key == ord("q"):
        return True

    # Also close if the user clicked the window's X button.
    return (
        cv2.getWindowProperty(
            window_name,
            cv2.WND_PROP_VISIBLE,
        )
        < 1
    )


def emit_event(event, event_handler):
    """Send a recognition event to an optional application handler."""

    # Only send events when both the event and handler exist.
    if event is not None and event_handler is not None:
        event_handler(event)


def print_recognition_event(event):
    """Print gesture events during standalone prototype testing."""

    # Display only gesture events for prototype testing.
    if event.get("event_type") == "gesture":
        print(event)

    # Landmark events can be printed when additional
    # recognition diagnostics are needed.
    # if event.get("event_type") == "landmarks":
    #     print(event)


# ============================================================
# 9. MAIN CAMERA APPLICATION
# ============================================================


def run_camera(
    event_handler=None,
    calibration: GestureCalibration | None = None,
    key_handler=None,
    enable_static_events=False,
    get_calibration=None,
    on_ready=None,
    should_stop=None,
    on_frame=None,
    get_camera=None,
    on_camera_failed=None,
    on_camera_lost=None,
):
    """Run the SlideKick camera and gesture recognition loop.

    Args:
        event_handler:
            Optional callback receiving standardized gesture and
            landmark events.

        calibration:
            Optional custom recognition settings. If omitted,
            SlideKick uses its tested default thresholds.

        get_calibration:
            Optional callable returning the current calibration. It is
            read every frame, so changes apply while the camera runs.
            Takes priority over calibration.

        on_ready:
            Optional callback run once the camera and recognizer are up.

        on_frame:
            Optional callback receiving each processed frame as JPEG
            bytes. When given, the frames go there instead of to a
            camera window, so no window is opened and the window keys
            (Q, Space) are not available.

        should_stop:
            Optional callable checked every frame. The loop exits and
            releases the camera when it returns True.

        get_camera:
            Optional callable returning the camera to use, a list_cameras()
            entry. Read every frame: when its id changes, the loop switches
            to it. Without it, SLIDEKICK_CAMERA_INDEX is used.

        on_camera_failed:
            Called when switching cameras fails. The old camera stays open.
            A successful switch calls on_ready again.

        on_camera_lost:
            Called when the open camera stops sending frames. Return True
            after pointing get_camera at another camera to switch to it;
            otherwise the loop ends.
    """

    # --------------------------------------------------------
    # A. Initialize camera window and capture device
    # --------------------------------------------------------
    window_name = create_camera_window() if on_frame is None else None

    current = get_camera() if get_camera is not None else None
    camera = open_camera(current["index"] if current else load_settings().camera_index)
    # Set once the open camera was lost, so a failed fallback ends the loop.
    lost = False
    # A camera switch in progress: (target camera, Future of open_with_frame).
    switcher = ThreadPoolExecutor(max_workers=1)
    pending = None

    # Resolve the recognition calibration once per camera session.
    # The UI or session manager may supply a custom configuration.
    if calibration is None:
        calibration = GestureCalibration()

    # --------------------------------------------------------
    # B. Initialize recognition and tracking state
    # --------------------------------------------------------

    # Store recent tracked hand positions as (timestamp, x, y).
    position_history: deque[tuple[float, float, float]] = deque(
        maxlen=POSITION_HISTORY_SIZE
    )

    # Store gesture lifecycle information across camera frames.
    gesture_state = GestureRecognitionState()

    static_state = StaticGestureState()
    motion_state = GestureArbitrationState()
    arbitration_state = SwipeStaticArbitrationState()

    # Track consecutive frames where no hand was detected.
    missed_hand_frames = 0

    # Track consecutive unsuccessful camera frame reads.
    failed_reads = 0

    # --------------------------------------------------------
    # C. Initialize Sprint 2 manual sample recording
    # --------------------------------------------------------

    # TOP(TEST) Used for S2 testing sample recorder.
    # This workflow remains available for manual evaluation.
    sample_recorder = SampleRecorder("data/evaluation/s2_recognition_samples.jsonl")

    # Labels assigned to consecutive evaluation samples.
    evaluation_labels = [
        "swipe_right",
        "swipe_left",
        "no_gesture",
    ]

    # Continue recording from the next expected sample label.
    evaluation_index = sample_recorder.next_label_index

    # The next sample waits until a hand is detected.
    pending_expected_gesture = None

    # BOTTOM(TEST)

    # --------------------------------------------------------
    # D. Verify the camera is available
    # --------------------------------------------------------

    if not camera.isOpened():
        print("Error: Could not open camera.")
        camera.release()
        if window_name is not None:
            close_camera_windows()
        return

    # --------------------------------------------------------
    # E. Start the MediaPipe recognition session
    # --------------------------------------------------------

    # Recover from an unavailable custom model before starting the session.
    try:
        runtime_recognizer = create_runtime_recognizer()
    except RuntimeError as exc:
        print(f"Error: {exc}")
        camera.release()
        switcher.shutdown()
        if window_name is not None:
            close_camera_windows()
        return

    with runtime_recognizer as recognizer:
        # MediaPipe VIDEO mode requires increasing timestamps.
        last_frame_time_stamp_ms = -1

        # Values displayed by the diagnostic overlay.
        last_gesture_name = "none"
        last_gesture_confidence = 0.0

        if on_ready is not None:
            on_ready()

        # ----------------------------------------------------
        # F. Main frame-processing loop
        # ----------------------------------------------------

        while True:
            if should_stop is not None and should_stop():
                break

            # Switch cameras when the selection changes mid-session. The new
            # camera opens on a helper thread while this one keeps streaming.
            wanted = get_camera() if get_camera is not None else None
            if (
                pending is None
                and wanted is not None
                and (current is None or wanted["id"] != current["id"])
            ):
                pending = (wanted, switcher.submit(open_with_frame, wanted["index"]))

            if pending is not None and pending[1].done():
                target, new_camera = pending[0], pending[1].result()
                pending = None
                if new_camera is not None and (
                    wanted is None or wanted["id"] != target["id"]
                ):
                    # The selection changed again meanwhile; the next frame
                    # starts a switch to the newer choice.
                    new_camera.release()
                elif new_camera is not None:
                    camera.release()
                    camera = new_camera
                    current = target
                    lost = False
                    failed_reads = 0
                    # A hand "jumping" between viewpoints must not read
                    # as a swipe, so start recognition over.
                    position_history.clear()
                    gesture_state = GestureRecognitionState()
                    static_state = StaticGestureState()
                    motion_state = GestureArbitrationState()
                    arbitration_state = SwipeStaticArbitrationState()
                    missed_hand_frames = 0
                    if on_ready is not None:
                        on_ready()
                elif (
                    on_camera_failed is not None
                    and wanted is not None
                    and wanted["id"] == target["id"]
                ):
                    # Only a failure of the current choice is reported; a
                    # newer choice gets its own switch on the next frame.
                    on_camera_failed()

            # Read the next camera frame.
            success, frame = camera.read()

            if not success:
                failed_reads += 1

                # Give up after too many failed reads in a row.
                if failed_reads >= MAX_FAILED_READS:
                    # Fall back to another camera once, if there is one.
                    if not lost and on_camera_lost is not None and on_camera_lost():
                        lost = True
                        failed_reads = 0
                        continue
                    # Keep going while the fallback camera is still opening.
                    if pending is not None:
                        failed_reads = 0
                        continue
                    print("Error: Could not read frame.")
                    break

                # Wait briefly before retrying so the camera
                # has time to warm up.
                time.sleep(0.03)
                continue

            # Reset failures after successfully reading a frame.
            failed_reads = 0

            # Mirror and convert the frame for MediaPipe.
            frame, mp_image = convert_frame_to_mediapipe(frame)

            # Create a timestamp in milliseconds.
            frame_timestamp_ms = int(time.monotonic() * 1000)

            # Ensure timestamps are strictly increasing.
            if frame_timestamp_ms <= last_frame_time_stamp_ms:
                frame_timestamp_ms = last_frame_time_stamp_ms + 1

            last_frame_time_stamp_ms = frame_timestamp_ms

            # Process the image using MediaPipe hand tracking.
            result = recognizer.recognize_for_video(
                mp_image,
                frame_timestamp_ms,
            )

            # Convert MediaPipe results into standardized
            # landmark and gesture events.
            gesture_event, landmark_event, missed_hand_frames = process_hand_detection(
                result,
                frame,
                position_history,
                gesture_state,
                missed_hand_frames,
                calibration=get_calibration() if get_calibration else calibration,
            )

            # Extract static classification from the same MediaPipe result.
            static_candidate = get_static_gesture_candidate(result)

            # Use the first hand's landmarks when available.
            static_hand_landmarks = (
                result.hand_landmarks[0] if result.hand_landmarks else []
            )

            # Resolve static recognition against movement and accepted swipes.
            accepted_static = arbitrate_static_gesture(
                candidate=static_candidate,
                hand_landmarks=static_hand_landmarks,
                current_time=time.monotonic(),
                motion_state=motion_state,
                static_state=static_state,
                arbitration_state=arbitration_state,
                swipe_event=gesture_event,
            )

            # Convert accepted static recognition into a canonical gesture event.
            static_gesture_event = None

            if accepted_static is not None:
                static_gesture_event = create_gesture_event(
                    gesture_name=accepted_static["gesture"],
                    confidence=accepted_static["confidence"],
                    timestamp=time.monotonic(),
                )

                # Only dispatch accepted static gestures when explicitly enabled.
                if enable_static_events:
                    emit_event(static_gesture_event, event_handler)

                # Diagnostic only: static commands remain disabled.
                print("Static gesture event:", static_gesture_event)
                print("Static dispatch enabled:", enable_static_events)

            # ------------------------------------------------
            # G. Sprint 2 evaluation sample recording
            # ------------------------------------------------

            # TOP TEST

            # Start recording when a sample is armed and
            # a hand has become visible.
            if (
                pending_expected_gesture is not None
                and sample_recorder.active_sample is None
                and landmark_event is not None
            ):
                sample_recorder.start_sample(
                    pending_expected_gesture,
                    landmark_event["timestamp"],
                )

                print(f"Hand detected. Recording: {pending_expected_gesture}")

                pending_expected_gesture = None

            # Record landmark observations and predictions
            # while an evaluation sample is active.
            if sample_recorder.active_sample is not None:
                if landmark_event is not None:
                    sample_recorder.record_landmarks(landmark_event)

                if gesture_event is not None:
                    sample_recorder.record_prediction(gesture_event)

                current_time = time.monotonic()

                # Finish the sample once its recording
                # duration has elapsed.
                if sample_recorder.should_finish_sample(current_time):
                    sample_recorder.finish_sample(current_time)
                    evaluation_index = sample_recorder.next_label_index

            # BOTTOM TEST

            # ------------------------------------------------
            # H. Process and emit recognition events
            # ------------------------------------------------

            # Store the latest gesture details for the overlay.
            if gesture_event is not None:
                last_gesture_name = gesture_event["gesture"]
                last_gesture_confidence = gesture_event["confidence"]

            # Send gesture and landmark events to the application.
            emit_event(gesture_event, event_handler)
            emit_event(landmark_event, event_handler)

            # ------------------------------------------------
            # I. Draw diagnostics and display camera preview
            # ------------------------------------------------

            # Overlay the recognition status and latest gesture.
            draw_recognition_diagnostic(
                frame,
                last_gesture_name,
                last_gesture_confidence,
            )

            if on_frame is not None:
                # Send the processed frame to the dashboard preview.
                # camera.read() paces the loop, so no waitKey is needed.
                preview = cv2.resize(frame, (WINDOW_WIDTH, WINDOW_HEIGHT))
                encoded, jpeg = cv2.imencode(
                    ".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 75]
                )
                if encoded:
                    on_frame(jpeg.tobytes())
                continue

            # Display the processed frame in the camera window.
            cv2.imshow(window_name, frame)

            # Process keyboard input and window events.
            key = cv2.waitKey(1) & 0xFF

            # ------------------------------------------------
            # J. Sprint 2 manual evaluation controls
            # ------------------------------------------------

            # TOP TEST

            # Press Space to arm the next labeled sample.
            # Recording begins when the hand is detected.
            if (
                key == ord(" ")
                and sample_recorder.active_sample is None
                and pending_expected_gesture is None
            ):
                pending_expected_gesture = evaluation_labels[evaluation_index]

                # Start each evaluation sample with fresh
                # recognition history and lifecycle state.
                position_history.clear()
                gesture_state = GestureRecognitionState()
                missed_hand_frames = 0

                print(
                    f"Sample {evaluation_index + 1}/"
                    f"{len(evaluation_labels)} armed: "
                    f"{pending_expected_gesture}. "
                    f"Waiting for hand..."
                )

            # BOTTOM TEST

            # ------------------------------------------------
            # K. Check whether the camera should close
            # ------------------------------------------------

            # Close when Q is pressed or the window is dismissed.
            if should_close_window(window_name, key):
                break

            if key_handler is not None:
                key_handler(key)

    # --------------------------------------------------------
    # L. Release camera resources
    # --------------------------------------------------------

    # Release the webcam after the recognition loop exits, and any camera a
    # switch was still opening.
    camera.release()
    if pending is not None and (opening := pending[1].result()) is not None:
        opening.release()
    switcher.shutdown()

    # Close all OpenCV windows created by the application.
    if window_name is not None:
        close_camera_windows()


# ============================================================
# 10. STANDALONE ENTRY POINT
# ============================================================

if __name__ == "__main__":
    # Run the camera with default calibration and print
    # recognized gesture events for development diagnostics.
    run_camera(print_recognition_event)
