# Tests of the interface: the widgets are created without a screen and driven like a user would.

import os

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFormLayout, QLineEdit, QMessageBox

from conftest import make_test_video, wait_until
from core.clip import Clip
from core.media import VideoMedia
from core.project import Project
from core.timeline_model import TimelineModel
from core.track import Track
from effects.audio_effects import GainEffect
from effects.video_effects import BlurEffect, TextOverlayEffect
from ui.effects_panel import EffectsPanel
from ui.export_dialog import ExportDialog
from ui.main_window import MainWindow
from ui.timeline_widget import TimelineWidget


@pytest.fixture
def video_path(tmp_path):
    return make_test_video(tmp_path / "video.mp4", seconds=4, fps=25)


@pytest.fixture
def window(qt_app):
    window = MainWindow()
    yield window
    window.modified = False  # no "save your changes?" question when the test closes it
    window.close()


def test_window_starts_with_an_empty_project(window):
    assert len(window.timeline_model.get_project().get_tracks()) == 2
    assert window.windowTitle() == "QuoiCoupez — Nouveau projet"
    assert not window.controls.isEnabled()


def test_imported_media_goes_to_the_library_once(window, video_path):
    media = window.add_media_file(video_path)
    again = window.add_media_file(video_path)
    assert media is again
    assert window.library.list_widget.count() == 1
    assert media.get_duration() == pytest.approx(4, abs=0.1)
    assert window.windowTitle().endswith("*")


def test_selected_clip_is_previewed_between_its_in_and_out_points(window, video_path):
    media = window.add_media_file(video_path)
    track = window.timeline_model.get_project().get_tracks()[0]
    clip = Clip(media, 1, 2, 0)
    clip.add_effect(BlurEffect())
    window.timeline_model.add_clip(track, clip)

    window.timeline.select_clip(clip)
    assert window.effects_panel.get_clip() is clip
    assert window.playback_worker.get_range() == (25, 49)
    assert window.controls.isEnabled()

    # The clip is shortened on the timeline: the preview follows.
    window.timeline_model.trim_clip(track, clip, 1, 1.5)
    window.timeline.clip_trimmed.emit(clip)
    assert window.playback_worker.get_range() == (25, 37)

    window.timeline.select_clip(None)
    assert window.effects_panel.get_clip() is None
    assert window.playback_worker.get_range() == (0, 99)


def test_save_then_open_gives_back_the_same_project(window, video_path, tmp_path, monkeypatch):
    media = window.add_media_file(video_path)
    clip = Clip(media, 0.5, 3, 1)
    clip.add_effect(TextOverlayEffect({"text": "Bonjour"}))
    window.timeline_model.add_clip(window.timeline_model.get_project().get_tracks()[1], clip)

    project_path = str(tmp_path / "mon montage")
    monkeypatch.setattr("ui.main_window.QFileDialog.getSaveFileName", lambda *args: (project_path, ""))
    assert window.save_project()
    assert os.path.isfile(project_path + ".qcp")
    assert window.windowTitle() == "QuoiCoupez — mon montage"

    window.new_project()
    assert window.library.list_widget.count() == 0
    assert all(track.get_clips() == [] for track in window.timeline_model.get_project().get_tracks())

    window.open_project(project_path + ".qcp")
    project = window.timeline_model.get_project()
    assert window.library.list_widget.count() == 1
    loaded_clip = project.get_tracks()[1].get_clips()[0]
    assert (loaded_clip.get_in_point(), loaded_clip.get_out_point(), loaded_clip.get_position()) == (0.5, 3, 1)
    assert loaded_clip.get_effects()[0].get_params()["text"] == "Bonjour"
    assert not window.modified


def test_unsaved_changes_are_asked_before_they_are_lost(window, video_path, monkeypatch):
    window.add_media_file(video_path)
    answers = []

    def answer_cancel(*args):
        answers.append("asked")
        return QMessageBox.Cancel

    monkeypatch.setattr("ui.main_window.QMessageBox.question", answer_cancel)
    window.new_project()
    assert answers == ["asked"]
    assert window.library.list_widget.count() == 1  # cancelled: nothing changed

    monkeypatch.setattr("ui.main_window.QMessageBox.question", lambda *args: QMessageBox.Discard)
    window.new_project()
    assert window.library.list_widget.count() == 0


def test_bad_project_file_shows_a_warning(window, tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr("ui.main_window.QMessageBox.warning", lambda *args: warnings.append(args[2]))
    path = tmp_path / "faux.qcp"
    path.write_text("pas un projet", encoding="utf-8")
    window.open_project(str(path))
    assert "faux.qcp" in warnings[0]
    assert window.windowTitle() == "QuoiCoupez — Nouveau projet"


# ---------- Timeline ----------

@pytest.fixture
def timeline():
    media = VideoMedia("video.mp4", "video", 10.0, (160, 120), 25.0, "")
    project = Project("Test")
    project.add_track(Track())
    project.add_track(Track())
    project.add_media(media)
    widget = TimelineWidget(TimelineModel(project))
    widget._keyframes[media.get_file_path()] = []  # no thumbnail thread for a file that does not exist
    widget.resize(900, 200)
    clip = Clip(media, 0, 4, 2)
    widget.timeline_model.add_clip(project.get_tracks()[0], clip)
    widget.clip = clip
    widget.media = media
    return widget


# Middle of the first track, at the given time in seconds.
def track_point(widget, seconds, track_index=0):
    x = widget.HEADER_WIDTH + seconds * widget.pixels_per_second
    y = widget._track_top(track_index) + widget.TRACK_HEIGHT // 2
    return QPoint(int(x), int(y))


def test_click_selects_a_clip_and_click_outside_clears_it(timeline):
    selected = []
    timeline.clip_selected.connect(selected.append)
    QTest.mouseClick(timeline, Qt.LeftButton, Qt.NoModifier, track_point(timeline, 4))
    QTest.mouseClick(timeline, Qt.LeftButton, Qt.NoModifier, track_point(timeline, 20))
    assert selected == [timeline.clip, None]


def test_drag_moves_a_clip_in_time_and_to_the_other_track(timeline):
    QTest.mousePress(timeline, Qt.LeftButton, Qt.NoModifier, track_point(timeline, 4))
    QTest.mouseMove(timeline, track_point(timeline, 9, track_index=1))
    QTest.mouseRelease(timeline, Qt.LeftButton, Qt.NoModifier, track_point(timeline, 9, track_index=1))
    tracks = timeline.timeline_model.get_project().get_tracks()
    assert timeline.clip in tracks[1].get_clips()
    assert timeline.clip.get_position() == pytest.approx(7)


def test_dragging_the_right_edge_trims_the_clip(timeline):
    QTest.mousePress(timeline, Qt.LeftButton, Qt.NoModifier, track_point(timeline, 6) - QPoint(2, 0))
    QTest.mouseMove(timeline, track_point(timeline, 4))
    QTest.mouseRelease(timeline, Qt.LeftButton, Qt.NoModifier, track_point(timeline, 4))
    assert timeline.clip.get_out_point() == pytest.approx(2, abs=0.1)
    assert timeline.timeline_model.get_project().get_total_duration() == pytest.approx(4, abs=0.1)


def test_delete_key_removes_the_selected_clip(timeline):
    timeline.select_clip(timeline.clip)
    QTest.keyClick(timeline, Qt.Key_Delete)
    assert timeline.timeline_model.get_project().get_tracks()[0].get_clips() == []
    assert timeline.selected_clip is None


def test_dropping_a_media_creates_a_clip(timeline):
    mime = QMimeData()
    mime.setData(TimelineWidget.MEDIA_MIME, timeline.media.get_file_path().encode("utf-8"))
    event = QDropEvent(QPointF(track_point(timeline, 15, track_index=1)), Qt.CopyAction, mime,
                       Qt.LeftButton, Qt.NoModifier)
    timeline.dropEvent(event)
    clips = timeline.timeline_model.get_project().get_tracks()[1].get_clips()
    assert len(clips) == 1
    assert clips[0].get_position() == pytest.approx(15)
    assert clips[0].get_duration() == 10


# ---------- Effects panel ----------

@pytest.fixture
def clip():
    media = VideoMedia("video.mp4", "video", 10.0, (160, 120), 25.0, "")
    return Clip(media, 0, 4, 0)


def test_effects_panel_is_disabled_without_a_clip():
    panel = EffectsPanel()
    assert not panel.add_button.isEnabled()


def test_effects_panel_adds_changes_and_removes_effects(clip):
    panel = EffectsPanel()
    changes = []
    panel.effects_changed.connect(changes.append)
    panel.set_clip(clip)

    panel.effect_choice.setCurrentIndex(panel.effect_choice.findData(BlurEffect))
    panel.add_button.click()
    assert isinstance(clip.get_effects()[0], BlurEffect)

    spin_box = panel.params_layout.itemAt(0, QFormLayout.ItemRole.FieldRole).widget()
    spin_box.setValue(12)
    assert clip.get_effects()[0].get_params()["intensity"] == 12

    panel.remove_button.click()
    assert clip.get_effects() == []
    assert len(changes) == 3


def test_audio_effects_are_marked_in_the_list(clip):
    panel = EffectsPanel()
    panel.set_clip(clip)
    panel.effect_choice.setCurrentIndex(panel.effect_choice.findData(GainEffect))
    panel.add_button.click()
    assert panel.effect_list.item(0).text() == "[Audio] Volume (gain)"


def test_wrong_color_turns_the_field_red_and_keeps_the_old_value(clip):
    panel = EffectsPanel()
    panel.set_clip(clip)
    panel.effect_choice.setCurrentIndex(panel.effect_choice.findData(TextOverlayEffect))
    panel.add_button.click()
    color_row = list(TextOverlayEffect.PARAMS).index("color")
    color_field = panel.params_layout.itemAt(color_row, QFormLayout.ItemRole.FieldRole).widget()
    line_edit = color_field.findChild(QLineEdit)
    QTest.keyClicks(line_edit, "zz")
    assert "border" in line_edit.styleSheet()
    assert clip.get_effects()[0].get_params()["color"] == "#FFFFFF"


# ---------- Export dialog ----------

def run_dialog(dialog, path):
    dialog.path_edit.setText(path)
    dialog.start_export()
    # The dialog is told the export ended by a signal, after the thread has finished.
    wait_until(lambda: dialog.export_button.isEnabled(), timeout=30)


def test_export_dialog_exports_the_timeline(window, video_path, tmp_path):
    media = window.add_media_file(video_path)
    window.timeline_model.add_clip(window.timeline_model.get_project().get_tracks()[0], Clip(media, 0, 1, 0))
    dialog = ExportDialog(window._make_export, window)
    run_dialog(dialog, str(tmp_path / "sortie"))
    assert dialog.status_label.text().startswith("Export terminé")
    assert dialog.progress_bar.value() == 100
    assert os.path.getsize(tmp_path / "sortie.mp4") > 0


def test_export_dialog_refuses_a_video_of_the_timeline(window, video_path):
    media = window.add_media_file(video_path)
    window.timeline_model.add_clip(window.timeline_model.get_project().get_tracks()[0], Clip(media, 0, 1, 0))
    size = os.path.getsize(video_path)
    dialog = ExportDialog(window._make_export, window)
    run_dialog(dialog, video_path)
    assert "vidéo du montage" in dialog.status_label.text()
    assert os.path.getsize(video_path) == size


def test_export_dialog_with_an_empty_timeline_shows_the_error(window, tmp_path):
    dialog = ExportDialog(window._make_export, window)
    run_dialog(dialog, str(tmp_path / "vide.mp4"))
    assert "timeline est vide" in dialog.status_label.text()


def test_export_dialog_refuses_a_missing_folder(window, tmp_path):
    dialog = ExportDialog(window._make_export, window)
    dialog.path_edit.setText(str(tmp_path / "absent" / "sortie.mp4"))
    dialog.start_export()
    assert "n'existe pas" in dialog.status_label.text()
    assert dialog.worker is None
