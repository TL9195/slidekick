"""Gate recognition events through the authoritative session state machine.

Lifecycle pause affects recognition commands, not the slideshow black-screen key.
"""

import logging
from collections.abc import Mapping
from typing import Any

from .contracts import SessionEvent, SessionState
from .gesture_command_controller import GestureCommandController
from .gesture_profile import GestureProfile
from .security_logging import log_security_event
from .session_controller import SessionController

logger = logging.getLogger(__name__)


class PresentationCommandError(RuntimeError):
    """A mapped presentation command failed to execute."""


class ProfileChangeError(RuntimeError):
    """Refused a gesture profile change."""


class SessionCoordinator:
    """Connect an existing session to a gesture command controller."""

    def __init__(
        self,
        session: SessionController | None = None,
        gestures: GestureCommandController | None = None,
    ) -> None:
        self.session = session if session is not None else SessionController()
        self.gestures = gestures if gestures is not None else GestureCommandController()
        self.last_error: str | None = None
        self.profile_name: str | None = None

    @property
    def state(self) -> SessionState:
        return self.session.state

    def start(self) -> SessionEvent:
        event = self.session.start()
        self.last_error = None
        return event

    def pause(self) -> SessionEvent:
        return self.session.pause()

    def resume(self) -> SessionEvent:
        return self.session.resume()

    def end(self) -> SessionEvent:
        return self.session.end()

    def apply_profile(self, profile: GestureProfile) -> None:
        """Apply prevalidated bindings only while the session is not running."""
        if not isinstance(profile, GestureProfile):
            raise ProfileChangeError("apply_profile needs a GestureProfile")
        if self.state is SessionState.RUNNING:
            raise ProfileChangeError(
                "Pause the session before changing the gesture profile"
            )
        self.gestures.set_gesture_bindings(profile.bindings)
        self.profile_name = profile.name

    def handle_event(self, event: Mapping[str, Any] | Any) -> bool:
        """Execute only bound gestures during RUNNING; ignore malformed input."""

        if self.state is not SessionState.RUNNING:
            return False

        if not isinstance(event, Mapping):
            log_security_event(
                event_type="malformed_event",
                component="session_coordinator",
                severity="WARNING",
                outcome="rejected",
            )
            return False

        if event.get("event_type") != "gesture":
            return False

        gesture = event.get("gesture")

        if not isinstance(gesture, str):
            log_security_event(
                event_type="malformed_event",
                component="session_coordinator",
                severity="WARNING",
                outcome="rejected",
            )
            return False

        if gesture not in self.gestures.gesture_bindings:
            return False

        try:
            result = self.gestures.handle_event(dict(event))

        except Exception as exc:
            self.last_error = "Presentation command failed"

            log_security_event(
                event_type="native_execution_failed",
                component="session_coordinator",
                severity="ERROR",
                outcome="failed",
            )

            raise PresentationCommandError(self.last_error) from exc
        if result is not True:
            self.last_error = f"Presentation command was not executed for {gesture}"
            raise PresentationCommandError(self.last_error)
        self.last_error = None
        return True
