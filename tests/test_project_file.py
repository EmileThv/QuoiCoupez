# Tests of the project save and open (core/project_file.py).

import json
import os

import pytest

from core.clip import Clip
from core.media import AudioMedia, ImageMedia, VideoMedia
from core.project import Project
from core.project_file import load_project, save_project
from core.track import Track
from effects.audio_effects import AUDIO_EFFECTS, EchoEffect
from effects.video_effects import VIDEO_EFFECTS, BlurEffect, TextOverlayEffect

ALL_EFFECTS = VIDEO_EFFECTS + AUDIO_EFFECTS


# A project with two tracks, three kinds of media and clips that have effects.
@pytest.fixture
def project(tmp_path):
    video = VideoMedia(str(tmp_path / "videos" / "plage.mp4"), "plage.mp4", 12.5, (1920, 1080), 30.0, "thumb.jpg")
    audio = AudioMedia(str(tmp_path / "musique.mp3"), "musique.mp3", 60.0, "")
    image = ImageMedia(str(tmp_path / "logo.png"), "logo.png", (200, 100), "")
    project = Project("Vacances")
    for media in (video, audio, image):
        project.add_media(media)

    first_clip = Clip(video, 1.5, 4.0, 0)
    first_clip.add_effect(BlurEffect({"intensity": 7}))
    first_clip.add_effect(TextOverlayEffect({"text": "Été 2026", "color": "#FF0000"}))
    second_clip = Clip(video, 6, 8, 2.5)
    top = Track()
    top.add_clip(first_clip)
    top.add_clip(second_clip)

    music_clip = Clip(audio, 0, 10, 0)
    music_clip.add_effect(EchoEffect({"delay": 0.5, "repeats": 2}))
    bottom = Track()
    bottom.add_clip(music_clip)
    bottom.add_clip(Clip(image, 0, 3, 4))

    project.add_track(top)
    project.add_track(bottom)
    return project


def test_saved_project_opens_identical(tmp_path, project):
    path = str(tmp_path / "vacances.qcp")
    save_project(project, path)
    loaded = load_project(path, ALL_EFFECTS)

    assert loaded.get_name() == "Vacances"
    assert loaded.get_save_path() == path
    assert [m.get_file_path() for m in loaded.get_media()] == [m.get_file_path() for m in project.get_media()]
    video = loaded.get_media()[0]
    assert isinstance(video, VideoMedia)
    assert video.get_resolution() == (1920, 1080)
    assert video.get_fps() == 30.0
    assert isinstance(loaded.get_media()[1], AudioMedia)
    assert loaded.get_media()[2].get_resolution() == (200, 100)

    top, bottom = loaded.get_tracks()
    first_clip, second_clip = top.get_clips()
    assert (first_clip.get_in_point(), first_clip.get_out_point(), first_clip.get_position()) == (1.5, 4.0, 0)
    assert second_clip.get_position() == 2.5
    assert first_clip.get_source() is second_clip.get_source()

    blur, text = first_clip.get_effects()
    assert isinstance(blur, BlurEffect)
    assert blur.get_params()["intensity"] == 7
    assert text.get_params()["text"] == "Été 2026"
    assert text.get_params()["color"] == "#FF0000"
    assert bottom.get_clips()[0].get_effects()[0].get_params()["repeats"] == 2


def test_media_paths_follow_the_project_folder(tmp_path, project):
    path = tmp_path / "vacances.qcp"
    save_project(project, str(path))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["media"][0]["path"] == os.path.join("videos", "plage.mp4")

    # The whole folder is moved: the media are found in their new place.
    moved = tmp_path / "copie"
    moved.mkdir()
    (moved / "vacances.qcp").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    loaded = load_project(str(moved / "vacances.qcp"), ALL_EFFECTS)
    assert loaded.get_media()[0].get_file_path() == str(moved / "videos" / "plage.mp4")


def test_media_used_by_a_clip_but_not_in_the_list_is_saved(tmp_path):
    video = VideoMedia(str(tmp_path / "a.mp4"), "a.mp4", 5.0, (640, 480), 25.0, "")
    track = Track()
    track.add_clip(Clip(video, 0, 2, 0))
    project = Project("Sans liste")
    project.add_track(track)
    path = str(tmp_path / "p.qcp")
    save_project(project, path)
    loaded = load_project(path, ALL_EFFECTS)
    assert loaded.get_tracks()[0].get_clips()[0].get_source().get_name() == "a.mp4"


def test_saving_again_replaces_the_file(tmp_path, project):
    path = str(tmp_path / "vacances.qcp")
    save_project(project, path)
    project.set_name("Vacances 2")
    save_project(project, path)
    assert load_project(path, ALL_EFFECTS).get_name() == "Vacances 2"
    assert sorted(os.listdir(tmp_path)) == ["vacances.qcp"]


def test_empty_project(tmp_path):
    path = str(tmp_path / "vide.qcp")
    save_project(Project("Vide"), path)
    loaded = load_project(path, ALL_EFFECTS)
    assert loaded.get_tracks() == []
    assert loaded.get_media() == []


def test_unknown_effect_is_refused(tmp_path, project):
    path = str(tmp_path / "vacances.qcp")
    save_project(project, path)
    with pytest.raises(ValueError, match="effet inconnu"):
        load_project(path, VIDEO_EFFECTS)


@pytest.mark.parametrize("content", [
    "pas du json",
    "[1, 2, 3]",
    '{"format": "autre", "version": 1}',
    '{"format": "quoicoupez", "version": 99}',
    '{"format": "quoicoupez", "version": 1, "name": "x"}',
    '{"format": "quoicoupez", "version": 1, "name": "x", "media": [], "tracks": [[{"media": 3}]]}',
])
def test_bad_files_are_refused(tmp_path, content):
    path = tmp_path / "mauvais.qcp"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_project(str(path), ALL_EFFECTS)


def test_bad_arguments(tmp_path, project):
    with pytest.raises(ValueError):
        save_project(None, str(tmp_path / "p.qcp"))
    with pytest.raises(TypeError):
        save_project("projet", str(tmp_path / "p.qcp"))
    with pytest.raises(TypeError):
        save_project(project, "")
    with pytest.raises(ValueError):
        load_project(None, ALL_EFFECTS)
    with pytest.raises(TypeError):
        load_project(str(tmp_path / "p.qcp"), None)
    with pytest.raises(FileNotFoundError):
        load_project(str(tmp_path / "absent.qcp"), ALL_EFFECTS)
