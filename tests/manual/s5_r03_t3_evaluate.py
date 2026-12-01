"""Evaluate independently captured T3 images against the active model."""

import json
from collections import defaultdict
from pathlib import Path

import mediapipe as mp
import numpy as np
from PIL import Image

from slidekick.recognition.static_gesture_recognizer import (
    STATIC_CONFIDENCE_THRESHOLD,
)

DATASET_DIR = Path("data/evaluation/s5_r03_t3")
MODEL_PATH = Path("models/custom_gesture.task")


def main():
    metadata_path = DATASET_DIR / "samples.jsonl"

    samples = [
        json.loads(line)
        for line in metadata_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    options = mp.tasks.vision.GestureRecognizerOptions(
        base_options=mp.tasks.BaseOptions(
            model_asset_path=str(MODEL_PATH.resolve()),
        ),
        running_mode=mp.tasks.vision.RunningMode.IMAGE,
        num_hands=1,
    )

    results_by_scenario = defaultdict(list)
    results_by_condition = defaultdict(list)

    failure_reasons = defaultdict(lambda: defaultdict(int))

    with mp.tasks.vision.GestureRecognizer.create_from_options(options) as recognizer:
        for sample in samples:
            image_path = DATASET_DIR / sample["image_path"]

            with Image.open(image_path) as image:
                rgb = np.ascontiguousarray(np.asarray(image.convert("RGB")))

            mp_image = mp.Image(
                image_format=mp.ImageFormat.SRGB,
                data=rgb,
            )

            result = recognizer.recognize(mp_image)

            prediction = "none"
            confidence = 0.0

            if result.gestures and result.gestures[0]:
                category = max(
                    result.gestures[0],
                    key=lambda item: item.score,
                )
                prediction = category.category_name
                confidence = float(category.score)

            accepted_pinch = (
                prediction == "pinch" and confidence >= STATIC_CONFIDENCE_THRESHOLD
            )

            expected_pinch = sample["expected_gesture"] == "pinch"
            correct = accepted_pinch == expected_pinch

            has_hand = bool(result.hand_landmarks)
            has_gesture = bool(result.gestures and result.gestures[0])

            failure_reason = None

            if not correct:
                if not has_hand:
                    failure_reason = "hand_not_detected"
                elif not has_gesture:
                    failure_reason = "no_classification"
                elif expected_pinch and prediction == "pinch":
                    failure_reason = "below_confidence_threshold"
                elif expected_pinch:
                    failure_reason = "wrong_classification"
                else:
                    failure_reason = "false_positive"

                print(
                    f"FAILED IMAGE: {sample['image_path']} "
                    f"| reason={failure_reason} "
                    f"| prediction={prediction} "
                    f"| confidence={confidence:.3f}"
                )

                condition = (
                    sample["scenario"],
                    sample["lighting"],
                    sample["orientation"],
                )

                failure_reasons[condition][failure_reason] += 1

            results_by_scenario[sample["scenario"]].append(correct)

            condition = (
                sample["scenario"],
                sample["lighting"],
                sample["orientation"],
            )

            results_by_condition[condition].append(correct)

            print(
                f"{sample['scenario']:15} "
                f"prediction={prediction:15} "
                f"confidence={confidence:.3f} "
                f"accepted_pinch={accepted_pinch} "
                f"correct={correct}"
            )

    print("\nResults by scenario")
    print("-" * 50)

    for scenario, outcomes in sorted(results_by_scenario.items()):
        correct = sum(outcomes)
        total = len(outcomes)

        print(f"{scenario:15} {correct}/{total} correct ({correct / total:.1%})")

    print("\nResults by lighting and orientation")
    print("-" * 70)

    for (scenario, lighting, orientation), outcomes in sorted(
        results_by_condition.items()
    ):
        correct = sum(outcomes)
        total = len(outcomes)

        print(
            f"{scenario:15} "
            f"{lighting:8} "
            f"{orientation:12} "
            f"{correct}/{total} "
            f"({correct / total:.1%})"
        )

    print("\nFailure analysis by condition")
    print("-" * 70)

    for condition, reasons in sorted(failure_reasons.items()):
        scenario, lighting, orientation = condition

        print(f"\n{scenario} | {lighting} | {orientation}")

        for reason, count in sorted(reasons.items()):
            print(f"  {reason}: {count}")


if __name__ == "__main__":
    main()
