"""Drives the real window (briefly visible)."""

import subprocess
import time

import pytest
from PIL import Image

from image_orchestrator import ui, video


@pytest.fixture
def window():
    root, app = ui.create_window()
    yield root, app
    root.destroy()


def wait(root, condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        root.update()
        time.sleep(0.01)


def test_refuses_then_accepts_and_runs(window, tmp_path):
    root, app = window
    src = tmp_path / "in"
    src.mkdir()
    Image.effect_noise((40, 30), 50).save(src / "a.png")
    (src / "video.mp4").write_bytes(b"x")
    assert app.start_button["state"] == "disabled"
    assert app.format_box["values"] == ("JPEG", "PNG")

    app.input_var.set(str(src))
    wait(root, lambda: "video.mp4" in app.status["text"])
    assert app.start_button["state"] == "disabled"
    assert app.output_var.get() == str(tmp_path / "in_sorted")

    (src / "video.mp4").unlink()
    ffmpeg = video._tool("ffmpeg")
    clip = ["-f", "lavfi", "-i", "testsrc2=s=64x48:d=1", "-c:v", "mpeg4", str(src / "clip.avi")]
    subprocess.run([ffmpeg, "-v", "error", *clip], check=True)
    app._schedule_scan(0)
    wait(root, lambda: app.input_ok)
    assert app.start_button["state"] == "normal"
    assert app.status["text"] == "✓ 1 image and 1 video found"
    app.video_var.set(False)
    assert app._read_options().video_target is None
    app.video_var.set(True)
    app.start_button.invoke()
    wait(root, lambda: app.last_output)
    assert {p.name for p in (tmp_path / "in_sorted").iterdir()} == {"image_1.jpg", "image_2.mp4"}
    assert len(app.table.get_children()) == 2
