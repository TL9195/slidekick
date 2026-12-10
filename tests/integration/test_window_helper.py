from unittest.mock import patch

import pytest

from windows_helper import app


@pytest.mark.parametrize(
    ("endpoint", "command"),
    [
        ("/next", "next"),
        ("/previous", "previous"),
        ("/pause", "pause"),
        ("/resume", "resume"),
    ],
)
def test_helper_command_endpoint_success(endpoint, command):
    """Verify all valid endpoints successfully invoke the adapter and return 200."""
    with (
        app.test_client() as client,
        patch("windows_helper.adapter.execute_command") as mock_execute,
    ):
        mock_execute.return_value = {
            "status": "success",
            "command": command,
        }
        response = client.post(endpoint)

    assert response.status_code == 200
    assert response.json == {
        "status": "success",
        "command": command,
    }
    mock_execute.assert_called_once_with(command)


def test_helper_command_endpoint_failure():
    """Verify native execution errors are caught and return a 500 status code."""
    with (
        app.test_client() as client,
        patch("windows_helper.adapter.execute_command") as mock_execute,
    ):
        mock_execute.return_value = {
            "status": "error",
            "error": "Native Execution Error",
            "command": "next",
            "message": "Mocked failure",
        }
        response = client.post("/next")

    assert response.status_code == 500
    assert response.json == {
        "status": "error",
        "error": "Native Execution Error",
        "command": "next",
        "message": "Mocked failure",
    }
    mock_execute.assert_called_once_with("next")


# ---------------------------------------------------------
# S4-SOC2 SECURITY COMPLIANCE TESTS (CC6.6)
# ---------------------------------------------------------


def test_health_endpoint_success():
    """S4-SOC2-NH3: Verify the health check endpoint returns 200 OK via GET."""
    with app.test_client() as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json == {"status": "ok", "service": "slidekick-native-helper"}


@pytest.mark.parametrize("endpoint", ["/next", "/previous", "/pause", "/resume"])
def test_helper_command_method_restriction(endpoint):
    """S4-SOC2-NH3: Verify command endpoints strictly reject GET requests."""
    with app.test_client() as client:
        # We enforce POST-only to prevent accidental execution via browser navigation
        response = client.get(endpoint)

    assert response.status_code == 405  # Method Not Allowed


def test_unsupported_route_rejection():
    """S4-SOC2-NH3: Verify unsupported routes are properly rejected."""
    with app.test_client() as client:
        response = client.post("/random_unsupported_hacker_route")

    assert response.status_code == 404  # Not Found


@pytest.mark.parametrize(
    ("endpoint", "method", "command"),
    [
        ("/next", "next_slide", "next"),
        ("/previous", "previous_slide", "previous"),
        ("/pause", "pause_presentation", "pause"),
        ("/resume", "resume_presentation", "resume"),
    ],
)
def test_helper_reports_unsuccessful_adapter_execution(endpoint, method, command):
    with (
        app.test_client() as client,
        patch(
            f"windows_helper.adapter.{method}",
            return_value=False,
        ) as mock_method,
    ):
        response = client.post(endpoint)

    mock_method.assert_called_once()
    assert response.status_code == 500
    assert response.json["status"] == "error"
    assert response.json["error"] == "Native Execution Error"
    assert response.json["command"] == command
