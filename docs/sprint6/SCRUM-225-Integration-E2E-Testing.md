# SCRUM-225: Backend Integration and End-to-End Regression Testing

## 1. Ticket Information

- Sprint: Sprint 6
- Contributor: Geon Ko
- Repository: TL9195/slidekick
- Feature Branch: scrum-225-integration-e2e-tests
- Target Branch: develop
- Implementation Commit: 2326c23
- Verification Date: December 10, 2026

## 2. Objective

Validate and improve the inherited SlideKick integration pipeline,
gesture recognition reliability, calibration behavior, command safety,
and real presentation control.

The scope includes automated regression testing, simulated frame-rate
evaluation, training integration assessment, physical hardware testing,
and PowerPoint end-to-end latency measurement.

## 3. Initial Test Baseline

The initial integration, performance, and smoke test suite produced:

| Metric | Result |
|---|---:|
| Passed | 57 |
| Expected failures | 1 |
| Skipped | 1 |
| Unexpected failures | 0 |
| Execution time | 2.20 seconds |

The inherited expected failure involved gesture recognition at 120 FPS.

The skipped test required a physical display and an active slideshow.

## 4. Defect Investigation and Resolution

### INT-01: Frame-Dependent Stationary Detection

#### Problem

The inherited swipe recognizer classified hand movement using a fixed
per-frame displacement threshold.

At higher frame rates, individual frame displacements became smaller,
causing valid movement to be incorrectly classified as stationary.

#### Resolution

- Implemented elapsed-time-aware stationary detection.
- Preserved the existing threshold at 30 FPS and below.
- Scaled the stationary threshold for higher frame rates.
- Preserved existing cooldown and gesture re-arming behavior.
- Removed the inherited strict XFAIL marker after verification.

#### Verification

- Original 120 FPS regression test passed.
- All 41 targeted recognition and integration tests passed.
- Added 20 parameterized regression cases.
- Verified left and right swipe recognition across five frame rates.
- Verified stationary-hand rejection.
- Verified duplicate-command prevention.

Tested simulated frame rates:

15, 30, 60, 90, and 120 FPS.

Status: Resolved within the tested scenarios.

### INT-02: Frame-Dependent Position History Capacity

#### Problem

The inherited recognition pipeline retained only 45 position samples.

At high frame rates, this fixed capacity reduced the available
movement history and could prevent valid swipes from reaching
the configured recognition criteria.

#### Defect Reproduction

Stress-test settings:

- Minimum displacement: 0.18
- Confidence threshold: 0.90
- Movement velocity: 0.5 normalized units per second
- Swipe duration: 0.8 seconds

| FPS | Original Buffer (45) | Experimental Buffer (240) |
|---:|---|---|
| 15 | PASS | PASS |
| 30 | PASS | PASS |
| 60 | PASS | PASS |
| 90 | PASS | PASS |
| 120 | FAIL | PASS |

#### Resolution

- Increased the position history capacity from 45 to 240 samples.
- Added time-based pruning using the configured swipe duration.
- Retained a bounded deque to control memory usage.
- Synchronized the performance test pipeline with the production
  camera history capacity.
- Added 15 permanent regression cases.

#### Verification

- Strict calibration right swipe: 5 cases passed.
- Strict calibration left swipe: 5 cases passed.
- History duration and capacity management: 5 cases passed.
- Final command safety suite: 40 passed.

Status: Resolved within the tested scenarios.

#### Limitation

The bounded 240-sample history does not guarantee coverage of every
possible calibration duration at arbitrarily high frame rates.

The verified frame rates used synthetic landmark inputs rather than
physical cameras operating at each frame rate.

### INT-03: Training-to-Activation Integration Gap

#### Finding

TrainingJobManager invokes run_local_training_job() and can report
a successful ready state without invoking run_evaluated_pipeline().

The evaluated pipeline separately implements model evaluation,
acceptance checking, and activation.

The camera uses models/custom_gesture.task as its recognition model.

#### Reproduction

A mock-based orchestration test produced:

- Training status: success
- Training outcome: ready
- Training stage: ready
- Candidate artifact exists: True
- Local training calls: 1
- Evaluation and activation pipeline calls: 0

#### Impact

Successful training does not independently establish that the candidate
model has been evaluated, accepted, activated, or loaded by the runtime.

#### Disposition

Status: Open.

This integration gap requires coordination with the custom gesture
training owner and further system-level verification.

No unverified model activation or actual retraining success is claimed.

## 5. New Automated Regression Coverage

| Category | New Test Cases |
|---|---:|
| Multi-frame-rate swipe recognition | 10 |
| Stationary-hand rejection | 5 |
| Continuous-motion duplicate prevention | 5 |
| Strict calibration recognition | 10 |
| History duration and capacity | 5 |
| Live calibration integration | 6 |
| Total | 41 |

The inherited command safety suite increased from 5 to 40 test cases.

## 6. Live Calibration Integration

Created:

tests/integration/test_live_calibration_pipeline.py

The tests connect the actual calibration HTTP API, backend state,
camera frame processing, swipe recognizer, session coordination,
and gesture command controller.

Synthetic landmarks and a recording presentation adapter are used
to make the tests deterministic and suitable for automated execution.

| Test ID | Scenario | Result |
|---|---|---|
| LC-01 | Default calibration recognition | PASS |
| LC-02 | Live confidence threshold update | PASS |
| LC-03 | Live minimum displacement update | PASS |
| LC-04 | Default calibration recovery | PASS |
| LC-05 | Invalid calibration update protection | PASS |
| LC-06 | Live cooldown update | PASS |

Result: 6/6 passed.

## 7. Custom Gesture Training Assessment

Executed existing training-related regression tests covering:

- Enrollment workflow
- Multiple gesture dataset preservation
- Dataset preparation
- Training job management
- Model acceptance
- Model activation
- Training pipeline behavior

Result: 43/43 passed.

Training and evaluation mocks are used by relevant existing tests.
These results do not establish successful physical model retraining.

### Actual MediaPipe Model Validation

| Model | File Size (bytes) | Result |
|---|---:|---|
| gesture_recognizer.task | 8373332 | PASS |
| custom_gesture.task | 8459829 | PASS |

Both existing model artifacts passed actual MediaPipe model validation.

## 8. Automated PowerPoint End-to-End Testing

### Environment

- Windows
- Python 3.11.9
- Microsoft PowerPoint
- MSS 10.2.0
- Real display and keyboard input
- Two visually distinct presentation slides
- Synthetic gesture landmark inputs

### Methodology

The automated test executes synthetic swipe inputs through the real
recognition and command pipeline.

The presentation adapter sends actual keyboard commands to PowerPoint.

Screen capture detects visible changes in a 200 by 200 pixel region
at the center of the monitored display.

Each run includes 20 trials:

- 10 next-slide commands
- 10 previous-slide commands
- 2 warm-up trials
- 18 measured trials

### Results

| Metric | Run 1 | Run 2 |
|---|---:|---:|
| Successful trials | 20/20 | 20/20 |
| Measured samples | 18 | 18 |
| Median latency (ms) | 40.605 | 13.313 |
| P95 latency (ms) | 43.718 | 28.621 |
| Minimum latency (ms) | 26.225 | 9.669 |
| Maximum latency (ms) | 53.899 | 29.348 |
| Execution time (seconds) | 38.12 | 38.15 |
| Warnings | 1 | 0 |

Combined successful trials: 40/40.

### MSS Compatibility Improvement

The first run identified a deprecated MSS API.

Replaced:

    mss.mss()

With:

    mss.MSS()

The second run completed without warnings or failures.

The observed latency differences are not attributed solely to this
API change because operating system scheduling, presentation rendering,
and screen capture timing may also affect the measurements.

### Measurement Limitations

These latency measurements exclude physical webcam acquisition and
MediaPipe inference time.

They represent the recognition processing interval through the
observed presentation screen change.

The screen polling interval also influences measurement precision.

### Raw Performance Evidence

- perf-results/2026-12-10_162114_end_to_end_slide_latency.csv
- perf-results/2026-12-10_162415_end_to_end_slide_latency.csv
- perf-results/summary.csv

The measurements were collected before the implementation was committed.
The CSV commit field identifies the HEAD revision at measurement time,
not a clean committed snapshot of every tested source modification.

## 9. Physical Hardware End-to-End Verification

Manual testing was performed using a physical webcam, SlideKick,
and Microsoft PowerPoint.

| Test ID | Scenario | Result |
|---|---|---|
| HW-01 | Camera activation | PASS |
| HW-02 | Right swipe navigation | PASS |
| HW-03 | Left swipe navigation | PASS |
| HW-04 | Repeated slide control | PASS |
| HW-05 | Stationary-hand rejection | PASS |
| HW-06 | Cooldown protection | PASS |
| HW-07 | Pause session | PASS |
| HW-08 | Resume session | PASS |
| HW-09 | End session | PASS |

Result: 9/9 manually verified scenarios passed.

Physical hardware results are contributor-reported manual observations.

Live application screenshots were deferred in favor of the planned
final presentation demonstration.

## 10. Final Regression and Code Quality Verification

The latest develop branch, including SCRUM-218 enrollment UI changes,
was integrated without merge conflicts.

Integrated develop revision: d674cc7

### Post-Merge Backend Results

| Metric | Result |
|---|---:|
| Passed | 710 |
| Skipped | 1 |
| Failed | 0 |
| Expected failures | 0 |
| Execution time | 5.19 seconds |
| Ruff lint | PASS |
| Formatting | 168 files compliant |

The skipped hardware-dependent PowerPoint latency test was separately
executed successfully in both dedicated local runs.

### Post-Merge Frontend Results

| Metric | Result |
|---|---:|
| Test files | 18/18 |
| Passed tests | 143/143 |
| Failed tests | 0 |
| Execution time | 7.87 seconds |
| Lint warnings | 0 |
| Lint errors | 0 |
| TypeScript check | PASS |
| Production build | PASS |
| Modules transformed | 59 |
| Build duration | 135 ms |

Combined automated passing tests: 853.

The successful regression and build results do not independently
establish complete real-world enrollment and model activation behavior.

## 11. Changed Files

### Production Code

- src/slidekick/recognition/camera.py
- src/slidekick/recognition/swipe_recognizer.py

### Automated Tests

- tests/performance/_pipeline.py
- tests/performance/test_command_safety.py
- tests/performance/test_end_to_end_slide_latency.py
- tests/integration/test_live_calibration_pipeline.py

### Performance Evidence

- perf-results/summary.csv
- perf-results/2026-12-10_162114_end_to_end_slide_latency.csv
- perf-results/2026-12-10_162415_end_to_end_slide_latency.csv

Implementation commit: 2326c23

Implementation changes:

- 9 files changed
- 365 insertions
- 24 deletions

## 12. Evidence Register

| Evidence ID | Description |
|---|---|
| E225-01 | Initial integration and performance baseline |
| E225-02A | Original 120 FPS defect resolution |
| E225-02B | Multi-frame-rate command safety verification |
| E225-03A | Initial position history evaluation |
| E225-03B | History capacity stress-test comparison |
| E225-03C | History buffer regression verification |
| E225-04 | Live calibration integration |
| E225-05A | Training integration baseline |
| E225-05B | Training-to-activation integration gap |
| E225-05C | Actual MediaPipe model validation |
| E225-06A | Initial automated PowerPoint E2E test |
| E225-06B | Final E2E latency and MSS compatibility |
| E225-07A-D | Hardware screenshots deferred to live demonstration |
| E225-08A | Full backend regression results |
| E225-08B | Full frontend regression results |
| E225-09A | Local code quality and build verification |
| E225-09B | Post-merge backend verification results |
| E225-09C | Post-merge frontend verification results |

## 13. Remaining Risks and Follow-Up

- Resolve or formally disposition INT-03 with the training owner.
- Verify the newly integrated enrollment UI with actual sample capture,
  training, acceptance, activation, and runtime recognition.
- Perform final system QA on the integrated release candidate.
- Verify production release readiness under SCRUM-227.
- Complete GitHub pull request checks and peer review.

## 14. Conclusion

SCRUM-225 improved gesture recognition reliability and expanded
integration and performance regression coverage.

Two recognition defects were resolved within the tested scenarios,
41 new automated regression cases were added, and the inherited
120 FPS expected failure was eliminated.

All 710 backend and 143 frontend regression tests passed after
integration with the latest develop revision.

Two automated PowerPoint E2E runs completed 40 successful transitions.
Nine additional physical hardware scenarios were manually verified.

The remaining training-to-activation integration gap is documented
for cross-feature follow-up and final system QA.

Status: Implementation and local verification complete.
Pull request review and CI verification pending.
