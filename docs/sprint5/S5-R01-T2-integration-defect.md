# S5-R01-T2 — Controller/backend integration defect

**Owner:** R01 (Joon Rho)
**Change:** `src/slidekick/gesture_command_controller.py` and `tests/integration/test_s5_r01_controller_dispatch.py`.

## Defect and reproduction

Before this change, `_execute_command()` created a dictionary of **bound adapter methods** for every command. Building that dictionary eagerly accesses `pause_presentation` and `resume_presentation` even when the recognized gesture maps only to `next`. An adapter exposing only slide navigation therefore raised `AttributeError` on a valid `next` gesture. The session coordinator treated it as a command failure and the backend suppressed the exception, returning `False` while the dashboard displayed an error.

## Fix

Resolve only the method required by the validated command, with `getattr(..., None)`. If that requested method is absent or not callable, return `False`, so `SessionCoordinator` can report an unsuccessful command without stopping the camera loop. Existing policy validation and session RUNNING guards remain in effect. This change does **not** relax permitted commands or add new capabilities to the adapter.

## Verification

- `test_next_command_succeeds_without_unrelated_adapter_methods` exercises the successful recognition → coordinator → controller → API-status path with a navigation-only adapter.
- `test_missing_requested_method_reports_failure_without_stopping_session` verifies that a truly missing requested action is rejected, the session remains RUNNING, no false success event is emitted, and an error is available to the frontend.
- Run `python -m pytest -q tests/integration/test_s5_r01_controller_dispatch.py tests/unit/test_gesture_command_controller.py tests/unit/test_api_server.py` plus the repository CI checks. Attach results with timestamp and SHA to Jira.

## Remaining limitations

This verifies the mocked adapter contract, **not** whether an OS keyboard event reached a live slideshow. The current dashboard still needs a manual error-state and webcam verification. The new tests and fix should be peer-reviewed before closing the ticket.
