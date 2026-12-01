"""Capture real webcam images for Sprint 5 R03 recognition evaluation."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import cv2

DEFAULT_OUTPUT = Path("data/evaluation/s5_r03_t3")

SCENARIO_LABELS = {
    "index_pinch": "pinch",
    "middle_pinch": "none",
    "ring_pinch": "none",
}


def capture_samples(
    scenario: str,
    count: int,
    output_dir: Path,
    lighting: str,
    orientation: str,
    camera_index: int,
) -> None:
    """Save manually confirmed webcam captures and evaluation metadata."""

    if count < 1:
        raise ValueError("Capture count must be positive")

    label = SCENARIO_LABELS[scenario]
    image_dir = output_dir / "images" / label
    metadata_path = output_dir / "samples.jsonl"

    camera = cv2.VideoCapture(camera_index)

    if not camera.isOpened():
        raise RuntimeError("Could not open the selected camera")

    captured = 0

    print(f"Scenario: {scenario}")
    print(f"Ground-truth label: {label}")
    print(f"Lighting: {lighting}")
    print(f"Orientation: {orientation}")
    print(f"Target: {count} images")
    print("SPACE = save image | Q = quit")

    try:
        while captured < count:
            success, frame = camera.read()

            if not success:
                print("Camera frame unavailable")
                break

            # Mirror the preview and saved image consistently.
            frame = cv2.flip(frame, 1)

            preview = frame.copy()

            cv2.putText(
                preview,
                f"{scenario}: {captured}/{count}",
                (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.9,
                (0, 255, 0),
                2,
            )

            cv2.imshow("SlideKick T3 Evaluation Capture", preview)

            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break

            if key != 32:
                continue

            sample_id = uuid4().hex
            filename = f"{scenario}_{sample_id}.jpg"
            image_path = image_dir / filename

            image_dir.mkdir(parents=True, exist_ok=True)

            if not cv2.imwrite(str(image_path), frame):
                raise RuntimeError("Failed to save captured image")

            metadata = {
                "sample_id": sample_id,
                "image_path": f"images/{label}/{filename}",
                "expected_gesture": label,
                "scenario": scenario,
                "lighting": lighting,
                "orientation": orientation,
                "captured_at_utc": datetime.now(UTC).isoformat(),
            }

            with metadata_path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(metadata) + "\n")

            captured += 1
            print(f"Saved {captured}/{count}: {filename}")

    finally:
        camera.release()
        cv2.destroyAllWindows()

    print(f"Captured {captured}/{count} images")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect real SlideKick gesture evaluation samples"
    )

    parser.add_argument(
        "--scenario",
        required=True,
        choices=sorted(SCENARIO_LABELS),
    )
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--lighting",
        choices=["normal", "bright", "dim"],
        default="normal",
    )
    parser.add_argument(
        "--orientation",
        choices=["front", "left_tilt", "right_tilt", "rotated"],
        default="front",
    )
    parser.add_argument("--camera-index", type=int, default=0)

    args = parser.parse_args()

    capture_samples(
        scenario=args.scenario,
        count=args.count,
        output_dir=args.output_dir,
        lighting=args.lighting,
        orientation=args.orientation,
        camera_index=args.camera_index,
    )


if __name__ == "__main__":
    main()
