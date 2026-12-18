import json
import os

from core.clip import Clip
from core.media import AudioMedia, ImageMedia, VideoMedia
from core.project import Project
from core.track import Track

FILE_FORMAT = "quoicoupez"
FILE_VERSION = 1
FILE_EXTENSION = ".qcp"


# Saves and opens a project as a JSON file (.qcp): its media, its tracks, its clips and their effects.
#
# The media paths are written relative to the project file when possible, so a folder holding the
# project and its videos can be moved or shared. The effects are written with their class name and
# their parameters; load_project() receives the effect classes it may create, so that core/ does
# not depend on effects/ (which needs OpenCV).


def save_project(project, path):
    if project is None:
        raise ValueError("project_file.save_project: project cannot be None")
    if not isinstance(project, Project):
        raise TypeError("project_file.save_project: project must be of type core.project.Project")
    _check_path("save_project", path)

    folder = os.path.dirname(os.path.abspath(path))
    media_list = project.get_media()
    # Media used by a clip but missing from the project list are saved too.
    for track in project.get_tracks():
        for clip in track.get_clips():
            if clip.get_source() not in media_list:
                media_list.append(clip.get_source())

    tracks_data = []
    for track in project.get_tracks():
        clips_data = []
        for clip in track.get_clips():
            clips_data.append(_clip_to_dict(clip, media_list))
        tracks_data.append(clips_data)

    data = {
        "format": FILE_FORMAT,
        "version": FILE_VERSION,
        "name": project.get_name(),
        "media": [_media_to_dict(media, folder) for media in media_list],
        "tracks": tracks_data,
    }

    # Written to a temporary file first, so a failed save never breaks an existing project file.
    temp_path = path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
    os.replace(temp_path, path)
    project.set_save_path(path)


def load_project(path, effect_classes):
    _check_path("load_project", path)
    if not isinstance(effect_classes, list):
        raise TypeError("project_file.load_project: effect_classes must be a list")

    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except json.JSONDecodeError as error:
        raise ValueError(f"ce fichier n'est pas un projet QuoiCoupez ({error})") from error
    if not isinstance(data, dict) or data.get("format") != FILE_FORMAT:
        raise ValueError("ce fichier n'est pas un projet QuoiCoupez")
    if data.get("version") != FILE_VERSION:
        raise ValueError(f"version de projet non prise en charge : {data.get('version')}")

    effects_by_name = {}
    for effect_class in effect_classes:
        effects_by_name[effect_class.__name__] = effect_class

    folder = os.path.dirname(os.path.abspath(path))
    try:
        project = Project(data["name"])
        media_list = []
        for media_data in data["media"]:
            media = _media_from_dict(media_data, folder)
            media_list.append(media)
            project.add_media(media)
        for clips_data in data["tracks"]:
            track = Track()
            for clip_data in clips_data:
                track.add_clip(_clip_from_dict(clip_data, media_list, effects_by_name))
            project.add_track(track)
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError(f"le fichier de projet est abîmé ({error})") from error

    project.set_save_path(path)
    return project


def _check_path(function_name, path):
    if path is None:
        raise ValueError(f"project_file.{function_name}: path cannot be None")
    if not isinstance(path, str) or path == "":
        raise TypeError(f"project_file.{function_name}: path must be a non-empty str")


def _media_to_dict(media, folder):
    data = {
        "path": _relative_path(media.get_file_path(), folder),
        "name": media.get_name(),
        "thumbnail_path": media.get_thumbnail_path(),
    }
    if isinstance(media, VideoMedia):
        data["type"] = "video"
        data["duration"] = media.get_duration()
        data["resolution"] = list(media.get_resolution())
        data["fps"] = media.get_fps()
    elif isinstance(media, AudioMedia):
        data["type"] = "audio"
        data["duration"] = media.get_duration()
    elif isinstance(media, ImageMedia):
        data["type"] = "image"
        data["resolution"] = list(media.get_resolution())
    else:
        raise TypeError(f"project_file.save_project: unknown media type {type(media).__name__}")
    return data


def _media_from_dict(data, folder):
    path = os.path.normpath(os.path.join(folder, data["path"]))
    media_type = data["type"]
    if media_type == "video":
        return VideoMedia(path, data["name"], data["duration"], tuple(data["resolution"]),
                          data["fps"], data["thumbnail_path"])
    if media_type == "audio":
        return AudioMedia(path, data["name"], data["duration"], data["thumbnail_path"])
    if media_type == "image":
        return ImageMedia(path, data["name"], tuple(data["resolution"]), data["thumbnail_path"])
    raise ValueError(f"type de média inconnu : {media_type}")


def _clip_to_dict(clip, media_list):
    effects_data = []
    for effect in clip.get_effects():
        effects_data.append({"effect": type(effect).__name__, "params": effect.get_params()})
    return {
        "media": media_list.index(clip.get_source()),
        "in_point": clip.get_in_point(),
        "out_point": clip.get_out_point(),
        "position": clip.get_position(),
        "effects": effects_data,
    }


def _clip_from_dict(data, media_list, effects_by_name):
    clip = Clip(media_list[data["media"]], data["in_point"], data["out_point"], data["position"])
    for effect_data in data["effects"]:
        effect_name = effect_data["effect"]
        if effect_name not in effects_by_name:
            raise ValueError(f"effet inconnu dans le projet : {effect_name}")
        effect_class = effects_by_name[effect_name]
        clip.add_effect(effect_class(effect_data["params"]))
    return clip


# A path relative to the project folder, or the absolute path if there is none
# (on Windows, a file on another drive than the project).
def _relative_path(path, folder):
    try:
        return os.path.relpath(os.path.abspath(path), folder)
    except ValueError:
        return os.path.abspath(path)
