"""mjpeg-streamer does not install OpenCV itself (see the `opencv` extra), so a missing cv2 must explain the fix."""

import os
import subprocess
import sys

import pytest

INSTALL_HINT = 'pip install "mjpeg-streamer[opencv]"'


def run_python(code: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env={**os.environ, **(env or {})}
    )


@pytest.mark.parametrize("statement", ["import mjpeg_streamer", "from mjpeg_streamer.cli import main"])
def test_missing_opencv_says_how_to_install_it(statement):
    result = run_python(f"import sys; sys.modules['cv2'] = None; {statement}")  # as if no OpenCV were installed
    assert result.returncode != 0
    assert "ModuleNotFoundError: mjpeg-streamer needs OpenCV" in result.stderr
    assert INSTALL_HINT in result.stderr


def test_a_broken_opencv_keeps_its_own_error(tmp_path):
    (tmp_path / "cv2").mkdir()
    (tmp_path / "cv2" / "__init__.py").write_text("import a_library_cv2_needs\n")
    result = run_python("import mjpeg_streamer", env={"PYTHONPATH": str(tmp_path)})
    assert "No module named 'a_library_cv2_needs'" in result.stderr
    assert INSTALL_HINT not in result.stderr
