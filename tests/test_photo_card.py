"""The photo card of the dashboard, run with node."""

from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_photo_card() -> None:
    """The card takes the frame of the right video, or says there is none."""
    script = Path(__file__).with_name("photo_card_test.js")
    result = subprocess.run(
        ["node", script], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
