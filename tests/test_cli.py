from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_cli_version_and_help(project_root: Path) -> None:
    version = subprocess.run(
        [sys.executable, "-m", "finaleffects", "--version"],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert version.returncode == 0
    assert "finaleffects 0.1.0" in version.stdout

    help_result = subprocess.run(
        [sys.executable, "-m", "finaleffects", "--help"],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_result.returncode == 0
    assert "gate" in help_result.stdout
