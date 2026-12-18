# Tests of the playback thread: it runs for real and its signals are read through Qt.

import pytest

from conftest import make_test_video, wait_until
from effects.video_effects import ColorCorrectionEffect, ImageOverlayEffect
from workers.playback_worker import PlaybackWorker


@pytest.fixture
def video(tmp_path):
    return make_test_video(tmp_path / "video.mp4", seconds=2, fps=25)


# Starts a worker and records the frames and positions it sends.
@pytest.fixture
def worker(video):
    worker = PlaybackWorker(video)
    worker.images = []
    worker.positions = []
    worker.finished_count = 0
    worker.frame_ready.connect(worker.images.append)
    worker.position_changed.connect(worker.positions.append)
    worker.playback_finished.connect(lambda: setattr(worker, "finished_count", worker.finished_count + 1))
    worker.start()
    yield worker
    worker.stop()


def test_reads_the_video_information(worker):
    assert worker.get_fps() == pytest.approx(25)
    assert worker.get_frame_count() == 50
    assert worker.get_range() == (0, 49)


def test_first_frame_is_shown_before_playing(worker):
    wait_until(lambda: len(worker.images) >= 1)
    assert worker.images[0].width() == 160
    assert not worker.is_playing()


def test_plays_to_the_end_then_stops(worker):
    worker.play()
    wait_until(lambda: worker.finished_count == 1, timeout=10)
    assert worker.positions[-1] == 49
    assert not worker.is_playing()


def test_range_stops_playback_at_the_clip_out_point(worker):
    worker.set_range(10, 20)
    worker.play()
    wait_until(lambda: worker.finished_count == 1)
    assert min(worker.positions) == 10
    assert max(worker.positions) == 20
    assert not worker.is_playing()

    # Play again after the end: it starts over from the in point.
    worker.positions.clear()
    worker.play()
    wait_until(lambda: worker.finished_count == 2)
    assert worker.positions[0] == 10


def test_seek_stays_inside_the_range(worker):
    worker.set_range(10, 20)
    worker.seek(40)
    wait_until(lambda: 20 in worker.positions)
    worker.seek(0)
    wait_until(lambda: 10 in worker.positions)
    worker.stop_playback()
    assert worker.get_range() == (10, 20)


def test_clear_range_plays_the_whole_video_again(worker):
    worker.set_range(10, 20)
    worker.clear_range()
    assert worker.get_range() == (0, 49)


def test_range_is_kept_inside_the_video(worker):
    worker.set_range(-5, 500)
    assert worker.get_range() == (0, 49)
    worker.set_range(30, 10)
    assert worker.get_range() == (30, 30)


def test_effects_change_the_paused_frame(worker):
    wait_until(lambda: len(worker.images) >= 1)
    plain = worker.images[-1]
    worker.set_effects([ColorCorrectionEffect({"brightness": 100})])
    wait_until(lambda: len(worker.images) >= 2)
    assert worker.images[-1] != plain


def test_a_broken_effect_is_reported_once_and_skipped(worker, tmp_path):
    errors = []
    worker.effect_failed.connect(errors.append)
    worker.set_effects([ImageOverlayEffect({"image_path": str(tmp_path / "missing.png")})])
    worker.play()
    wait_until(lambda: worker.finished_count == 1, timeout=10)
    assert len(errors) == 1
    assert "Image / logo" in errors[0]


def test_bad_arguments(video, tmp_path):
    with pytest.raises(FileNotFoundError):
        PlaybackWorker(str(tmp_path / "missing.mp4"))
    with pytest.raises(TypeError):
        PlaybackWorker(42)
    worker = PlaybackWorker(video)
    with pytest.raises(TypeError):
        worker.seek(1.5)
    with pytest.raises(TypeError):
        worker.set_range(0, 2.5)
    with pytest.raises(TypeError):
        worker.set_effects("flou")
