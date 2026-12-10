# SCRUM-223 - Calibration Backend and Baseline Audit

## 1. Audit Information

- Project: SlideKick
- Sprint: 6
- Ticket: SCRUM-223
- Author: Geon Ko
- Date: December 9, 2026
- Baseline Commit: 242962f
- Working Branch: scrum-223-calibration-audit
- Pull Request Target: develop
- Status: Technical Audit Completed

## 2. Objective

Evaluate the inherited SlideKick application, establish a
reproducible development environment, verify existing functionality,
identify calibration backend defects, and establish the technical
baseline for Sprint 6 implementation and release verification.

## 3. Development Environment

| Component | Verified Configuration |
|---|---|
| Operating System | Windows 11 |
| Python | 3.11.9 |
| Node.js | 20.20.2 |
| npm | 10.8.2 |
| MediaPipe | 0.10.35 |
| OpenCV | 5.0.0 |
| NumPy | 2.4.6 |
| Backend | Flask |
| Frontend | React / Vite |
| Python Environment | Isolated virtual environment |
| Camera | UVC HD Camera |

Backend and frontend dependencies were installed successfully.
Python dependency consistency checks reported no broken requirements.

The frontend dependency installation reported zero vulnerabilities.

The environment doctor initially encountered a Windows CP949
subprocess decoding error. Setting PYTHONUTF8=1 resolved the
observed issue for the current PowerShell session.

Final environment doctor results:

- Passed: 11
- Warnings: 0
- Failed: 0

The encoding workaround is temporary. A permanent source-level
solution remains a follow-up task.

## 4. Baseline Automated Test Results

| Test Suite | Passed | Failed | Skipped | Xfailed |
|---|---:|---:|---:|---:|
| Backend pytest | 647 | 0 | 1 | 1 |
| Frontend Vitest | 143 | 0 | 0 | 0 |
| Total | 790 | 0 | 1 | 1 |

All 18 frontend test files passed.

No unexpected automated test failures were observed.

### Known Expected Failure

File: tests/performance/test_command_safety.py

Test: test_high_frame_rate_swipe_sends_one_command

The existing test identifies an issue where movement at 120 FPS
is incorrectly classified as stationary.

This issue should be coordinated with the recognition and
reliability owner and verified during final regression testing.

### Skipped Test

File: tests/performance/test_end_to_end_slide_latency.py

This test requires a display and an active presentation.

Physical slide navigation and end-to-end latency verification
remain pending.

## 5. Manual Functional Verification

| Test | Result |
|---|---|
| Application startup | PASS |
| Dashboard accessibility | PASS |
| Camera initialization | PASS |
| Live gesture recognition | PASS |
| Calibration settings display | PASS |
| Recognition strictness changed from 55% to 65% | PASS |
| Calibration settings saved | PASS |
| Recognition after calibration change | PASS |
| Settings retained after navigation | PASS |
| Settings retained after application restart | PASS |
| Stored default calibration values verified | PASS |

Gesture recognition was manually observed.
Quantitative recognition accuracy and physical presentation
latency were not measured during this audit.

## 6. Calibration Backend Architecture

Primary components:

- src/slidekick/api_server.py
- src/slidekick/recognition/swipe_recognizer.py
- src/slidekick/recognition/camera.py
- src/slidekick/app.py
- frontend/src/settings/calibrationSettings.ts
- data/calibration.json

Existing endpoints:

- GET /api/calibration
- PUT /api/calibration

Existing implementation supports:

- Required field validation
- Numeric type validation
- Boolean input rejection
- Calibration threshold validation
- Local JSON persistence
- Loading saved calibration during backend initialization
- Default fallback for supported file-loading errors
- Runtime calibration retrieval by the recognition pipeline

The existing implementation should be preserved and hardened
rather than replaced.

## 7. Confirmed Calibration Defects

The following defects were reproduced through direct validation
function calls and Flask HTTP test-client requests.

All HTTP reproductions used temporary directories to avoid
modifying actual user calibration settings.

| ID | Invalid Input | Expected HTTP | Actual HTTP | File Created |
|---|---|---:|---:|---|
| CAL-01 | NaN swipe cooldown | 400 | 200 | Yes |
| CAL-02 | Positive infinite swipe cooldown | 400 | 200 | Yes |
| CAL-03 | Positive infinite maximum swipe duration | 400 | 200 | Yes |
| CAL-04 | Integer value of 10**400 | 400 | 500 | No |

### CAL-01 and CAL-02

Non-finite cooldown values bypass the existing negative-value
validation condition.

Potential impact: gesture re-arming and subsequent command
execution may be disrupted.

### CAL-03

Positive infinity bypasses the existing duration ordering checks.

Potential impact: the intended maximum swipe duration constraint
may no longer function correctly.

### CAL-04

An oversized integer causes an unhandled OverflowError during
conversion to float in parse_calibration().

The HTTP endpoint returns an internal server error instead of
a controlled client validation error.

These four failing input cases are confirmed. Their physical
gesture-recognition effects have not yet been measured.

## 8. Additional Risks Identified Through Code Review

The following concerns require implementation-level verification:

- Calibration files are written directly rather than atomically.
- File-writing exceptions are not explicitly handled by the
  calibration endpoint.
- Calibration updates do not visibly use the backend lock.
- File encoding is not explicitly specified.
- Calibration documentation contains outdated implementation notes.
- Non-finite values may also affect persisted configuration loading.

These concerns are not all confirmed runtime defects.

## 9. Existing Calibration Test Coverage

Relevant test files:

- tests/unit/test_api_server.py
- tests/recognition/test_swipe_recognizer.py
- tests/integration/test_recognition_event_pipeline.py

Existing coverage includes:

- Calibration persistence
- Backend restart behavior
- Invalid field rejection
- Negative cooldown rejection
- Boolean rejection
- Invalid displacement rejection
- Custom confidence thresholds
- Custom swipe durations
- Custom cooldown behavior
- Calibration forwarding to the recognition pipeline

Identified coverage gaps include non-finite numeric inputs,
numeric overflow, storage failure recovery, preservation of
previous settings, and concurrent update behavior.

## 10. CI/CD Infrastructure Assessment

Workflow: .github/workflows/ci.yml

Existing jobs:

1. Lint and Unit Tests
2. Gesture Smoke Tests
3. Frontend Lint, Tests and Build
4. Security Checks

Existing capabilities:

- Pull request checks targeting develop and production
- Push checks across branches
- Manual workflow execution
- Python and Node.js version configuration
- Backend linting and formatting checks
- Unit, integration, recognition and performance tests
- Frontend linting, type checking, tests and production build
- Frontend build artifact retention
- Gitleaks secret detection
- pip-audit dependency scanning
- Bandit static security analysis
- npm dependency auditing

The workflow currently uses Ubuntu runners.

The workflow configuration was inspected locally. Remote GitHub
Actions execution, branch protection, Windows CI compatibility,
and final release automation have not yet been verified.

## 11. Sprint 6 Follow-up Plan

| Ticket | Planned Work |
|---|---|
| SCRUM-224 | Calibration validation and persistence hardening |
| SCRUM-225 | Integration and end-to-end regression testing |
| SCRUM-226 | CI/CD hardening and release security verification |
| SCRUM-227 | Final system QA and defect closure |
| SCRUM-228 | Calibration demonstration and final QA evidence |

Recommended implementation priorities:

1. Reject all non-finite calibration values.
2. Convert numeric overflow into controlled validation errors.
3. Protect existing settings from failed file writes.
4. Improve persistence error handling and recovery.
5. Add automated regression tests for confirmed defects.
6. Verify live calibration updates and restart persistence.
7. Re-run the complete backend and frontend test suites.
8. Verify GitHub Actions results and release readiness.

## 12. Outstanding Verification

- Permanent Windows encoding fix
- Python 3.10 training environment
- Custom gesture training and model activation
- Physical presentation navigation
- End-to-end slide latency
- Remote GitHub Actions execution
- Branch protection and release workflow
- Calibration storage failure and concurrency behavior

## 13. Conclusion

The inherited SlideKick application runs successfully in the
configured Windows development environment.

The existing automated baseline contains 790 passing tests,
one skipped test, and one expected failure, with no unexpected
failures.

Four additional calibration validation failure cases were
successfully reproduced during this audit.

The findings establish the technical baseline for subsequent
Sprint 6 implementation, regression testing, and release QA.

No application source code was modified during this audit.
All implementation changes will be handled through subsequent
Jira tickets and pull requests targeting develop.
