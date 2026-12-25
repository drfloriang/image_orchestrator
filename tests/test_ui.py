"""Drives the real window (briefly visible)."""

import time

import pytest
from PIL import Image

from image_orchestrator import ui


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
    app._schedule_scan(0)
    wait(root, lambda: app.input_ok)
    assert app.start_button["state"] == "normal"
    app.start_button.invoke()
    wait(root, lambda: app.last_output)
    assert (tmp_path / "in_sorted" / "image_1.jpg").exists()
    assert len(app.table.get_children()) == 1
