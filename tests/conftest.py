import os
import shutil
import subprocess
import time

import pytest

# The interface tests run without a screen, also on a computer with no display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication


# One Qt application for the whole test run, created before any widget.
@pytest.fixture(scope="session", autouse=True)
def qt_app():
    return QApplication.instance() or QApplication([])


# Lets Qt deliver its signals until condition() is true, or fails after timeout seconds.
def wait_until(condition, timeout=5):
    end = time.time() + timeout
    while not condition():
        if time.time() > end:
            raise AssertionError("waited too long")
        QCoreApplication.processEvents()
        time.sleep(0.01)


# Creates a small video file with FFmpeg: a frame counter on a test pattern, and a sound if wanted.
def make_test_video(path, seconds=2, fps=25, with_audio=True):
    if shutil.which("ffmpeg") is None:
        pytest.skip("FFmpeg n'est pas installé")
    command = ["ffmpeg", "-y", "-loglevel", "error",
               "-f", "lavfi", "-i", f"testsrc=size=160x120:rate={fps}:duration={seconds}"]
    if with_audio:
        command += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", "aac"]
    command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(command, check=True)
    return str(path)
