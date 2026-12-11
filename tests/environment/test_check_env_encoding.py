"""Regression tests for environment doctor subprocess encoding."""

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
run_command = runpy.run_path(str(ROOT / "scripts/check_env.py"))["run"]


def test_subprocess_decodes_utf8_output():
    result = run_command(
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(bytes.fromhex('e2949c'))",
        ]
    )

    assert result.returncode == 0
    assert result.stdout == "\u251c"


def test_subprocess_handles_invalid_utf8_output():
    result = run_command(
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(bytes([255]))",
        ]
    )

    assert result.returncode == 0
    assert result.stdout == "\ufffd"


def test_subprocess_preserves_failure_status():
    result = run_command(
        [
            sys.executable,
            "-c",
            "import sys; sys.stderr.buffer.write(bytes([255])); sys.exit(7)",
        ]
    )

    assert result.returncode == 7
    assert result.stderr == "\ufffd"
