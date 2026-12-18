import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import math
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QMainWindow, QMessageBox, QScrollArea, QVBoxLayout, QWidget,
)

from core.media import VideoMedia
from core.project import Project
from core import project_file
from core.timeline_model import TimelineModel
from core.track import Track
from effects.audio_effects import AUDIO_EFFECTS
from effects.video_effects import VIDEO_EFFECTS
from ui.controls_widget import ControlsWidget
from ui.effects_panel import EffectsPanel
from ui.export_dialog import ExportDialog
from ui.icons import load_icon
from ui.media_library import MediaLibraryWidget
from ui.preview_widget import PreviewWidget
from ui.timeline_widget import TimelineWidget
from video.decoder import get_video_metadata
from video.exporter import VideoExporter
from video.thumbnail import generate_thumbnail
from workers.playback_worker import PlaybackWorker

THUMBNAIL_DIR = os.path.join(tempfile.gettempdir(), "quoicoupez_thumbnails")
PROJECT_FILTER = f"Projet QuoiCoupez (*{project_file.FILE_EXTENSION})"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1280, 720)

        self.timeline_model = TimelineModel(self._build_project())
        # True when the project has changes that are not saved yet.
        self.modified = False

        self.library = MediaLibraryWidget()
        self.library.setMinimumWidth(260)
        self.library.list_widget.itemDoubleClicked.connect(self._preview_item)
        self.preview = PreviewWidget()
        self.controls = ControlsWidget(self)
        self.timeline = TimelineWidget(self.timeline_model)
        timeline_scroll = QScrollArea()
        timeline_scroll.setWidget(self.timeline)
        timeline_scroll.setWidgetResizable(True)
        timeline_scroll.setMinimumHeight(200)
        self.effects_panel = EffectsPanel()
        self.effects_panel.setMinimumWidth(280)
        self.timeline.clip_selected.connect(self._on_clip_selected)
        self.timeline.clip_trimmed.connect(self._on_clip_trimmed)
        self.effects_panel.effects_changed.connect(self._on_effects_changed)

        top = QHBoxLayout()
        top.addWidget(self.library, 1)
        top.addWidget(self.preview, 3)
        top.addWidget(self.effects_panel, 1)

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.addLayout(top, 3)
        layout.addWidget(self.controls)
        layout.addWidget(timeline_scroll, 1)
        self.setCentralWidget(central)

        self.playback_worker = None
        self.playback_path = None
        self.controls.setEnabled(False)

        file_menu = self.menuBar().addMenu("Fichier")
        self._add_menu_action(file_menu, "Nouveau projet", "Ctrl+N", self.new_project)
        self._add_menu_action(file_menu, "Ouvrir un projet…", "Ctrl+O", self.open_project)
        self._add_menu_action(file_menu, "Enregistrer", "Ctrl+S", self.save_project)
        self._add_menu_action(file_menu, "Enregistrer sous…", "Ctrl+Shift+S", self.save_project_as)
        file_menu.addSeparator()
        import_action = QAction(load_icon("import"), "Importer un média…", self)
        import_action.setShortcut(QKeySequence("Ctrl+I"))
        import_action.triggered.connect(self.import_media)
        file_menu.addAction(import_action)
        export_action = QAction(load_icon("export"), "Exporter…", self)
        export_action.setShortcut(QKeySequence("Ctrl+E"))
        export_action.triggered.connect(self.open_export_dialog)
        file_menu.addAction(export_action)

        # Espace : lecture / pause (un champ de texte qui a le focus garde la touche pour lui)
        play_pause = QShortcut(QKeySequence(Qt.Key_Space), self)
        play_pause.activated.connect(self._toggle_playback)

        self.timeline_model.changed.connect(self._mark_modified)
        self.effects_panel.effects_changed.connect(self._mark_modified)
        self._update_title()

    def _add_menu_action(self, menu, text, shortcut, slot):
        action = QAction(text, self)
        action.setShortcut(QKeySequence(shortcut))
        # The triggered signal gives a "checked" value that the slots do not want.
        action.triggered.connect(lambda checked=False: slot())
        menu.addAction(action)
        return action

    def _mark_modified(self, *args):
        if not self.modified:
            self.modified = True
            self._update_title()

    def _update_title(self):
        title = f"QuoiCoupez — {self.timeline_model.get_project().get_name()}"
        if self.modified:
            title += " *"
        self.setWindowTitle(title)

    # Starts an empty project, after asking to save the current one if it has changes.
    def new_project(self):
        if not self._confirm_discard_changes():
            return
        self._show_project(self._build_project())

    # Opens a .qcp file. With no path given, asks the user for one.
    def open_project(self, path=None):
        if not self._confirm_discard_changes():
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Ouvrir un projet", "", PROJECT_FILTER)
        if not path:
            return
        try:
            project = project_file.load_project(path, VIDEO_EFFECTS + AUDIO_EFFECTS)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Ouverture impossible", f"{os.path.basename(path)} : {error}")
            return
        self._show_project(project)

        missing = []
        for media in project.get_media():
            if not os.path.isfile(media.get_file_path()):
                missing.append(media.get_name())
        if missing:
            QMessageBox.warning(
                self, "Médias introuvables",
                "Ces fichiers ont été déplacés ou supprimés, leurs clips ne peuvent pas être lus :\n"
                + "\n".join(missing),
            )

    # Saves the project in its file, or asks for a file the first time. Returns True if it was saved.
    def save_project(self):
        path = self.timeline_model.get_project().get_save_path()
        if path is None:
            return self.save_project_as()
        return self._save_to(path)

    # Asks for a file name, then saves the project in it. Returns True if it was saved.
    def save_project_as(self):
        project = self.timeline_model.get_project()
        default_path = project.get_save_path() or project.get_name() + project_file.FILE_EXTENSION
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le projet", default_path, PROJECT_FILTER)
        if not path:
            return False
        if not path.endswith(project_file.FILE_EXTENSION):
            path += project_file.FILE_EXTENSION
        # The project takes the name of its file, as in most editors.
        project.set_name(os.path.splitext(os.path.basename(path))[0])
        return self._save_to(path)

    def _save_to(self, path):
        try:
            project_file.save_project(self.timeline_model.get_project(), path)
        except OSError as error:
            QMessageBox.warning(self, "Enregistrement impossible", f"{path} : {error}")
            return False
        self.modified = False
        self._update_title()
        self.statusBar().showMessage(f"Projet enregistré : {path}", 5000)
        return True

    # Asks what to do with unsaved changes. Returns False if the user cancelled.
    def _confirm_discard_changes(self):
        if not self.modified:
            return True
        answer = QMessageBox.question(
            self, "Modifications non enregistrées",
            "Le projet a des modifications non enregistrées. Voulez-vous les enregistrer ?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Save:
            return self.save_project()
        return answer == QMessageBox.Discard

    # Replaces the project shown in the window: library, timeline, preview and effects panel.
    def _show_project(self, project):
        self._stop_playback_worker()
        self.controls.setEnabled(False)
        self.timeline.select_clip(None)
        # The timeline needs tracks to receive clips, even for a project saved without any.
        while len(project.get_tracks()) < 2:
            project.add_track(Track())

        self.library.clear()
        for media in project.get_media():
            thumbnail_path = media.get_thumbnail_path()
            # The thumbnails are in a temporary folder that may have been emptied since the save.
            if not os.path.isfile(thumbnail_path) and os.path.isfile(media.get_file_path()):
                try:
                    media.set_thumbnail_path(self._make_thumbnail(media.get_file_path()))
                except (OSError, ValueError):
                    pass  # an unreadable video is shown without a thumbnail
            self.library.add_media(media)

        self.timeline_model.set_project(project)
        self.modified = False
        self._update_title()

    def _toggle_playback(self):
        if self.playback_worker is None:
            return
        if self.playback_worker.is_playing():
            self.playback_worker.pause()
        else:
            self.playback_worker.play()

    def open_export_dialog(self):
        ExportDialog(self._make_export, self).exec()

    # Prépare l'export du montage (copie du projet faite ici, dans le thread de l'interface)
    def _make_export(self, output_path):
        try:
            exporter = VideoExporter(self.timeline_model.get_project(), output_path)
        except ValueError as error:
            # Timeline vide... : l'erreur est affichée par la boîte de dialogue comme un échec d'export.
            def failed_export(on_progress, message=str(error)):
                raise ValueError(message)
            return failed_export
        return exporter.export

    # Projet vide avec deux pistes : les clips viennent du glisser-déposer depuis la bibliothèque.
    def _build_project(self):
        project = Project("Nouveau projet")
        project.add_track(Track())
        project.add_track(Track())
        return project

    # Demande des fichiers vidéo à l'utilisateur et les ajoute au projet et à la bibliothèque
    def import_media(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Importer des médias", "assets", "Vidéos (*.mp4 *.avi *.mov *.mkv);;Tous les fichiers (*)"
        )
        for path in paths:
            try:
                self.add_media_file(path)
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "Import impossible", f"{os.path.basename(path)} : {error}")

    # Lit les métadonnées, génère la miniature, puis enregistre le média (retourne le VideoMedia)
    def add_media_file(self, path):
        project = self.timeline_model.get_project()
        path = os.path.abspath(path)
        for media in project.get_media():
            if media.get_file_path() == path:
                return media

        metadata = get_video_metadata(path)
        thumbnail_path = self._make_thumbnail(path)

        media = VideoMedia(
            path, os.path.basename(path), metadata["duration"],
            metadata["resolution"], metadata["fps"], thumbnail_path,
        )
        project.add_media(media)
        self.library.add_media(media)
        self._mark_modified()
        return media

    # Saves a thumbnail of the video in the temporary folder and returns its path
    def _make_thumbnail(self, path):
        os.makedirs(THUMBNAIL_DIR, exist_ok=True)
        thumbnail_path = os.path.join(THUMBNAIL_DIR, f"{abs(hash(path))}.jpg")
        generate_thumbnail(path, thumbnail_path)
        return thumbnail_path

    # Double-clic sur un média de la bibliothèque : l'affiche dans l'aperçu, sans effets
    def _preview_item(self, item):
        self.timeline.select_clip(None)
        self._start_playback_worker(item.data(Qt.UserRole).get_file_path())

    # Clip sélectionné sur la timeline : l'aperçu lit sa source à partir de son point d'entrée,
    # avec ses effets, et le panneau d'effets affiche ses effets.
    def _on_clip_selected(self, clip):
        self.effects_panel.set_clip(clip)
        if clip is None:
            if self.playback_worker is not None:
                self.playback_worker.set_effects([])
                self.playback_worker.clear_range()
            return

        path = clip.get_source().get_file_path()
        if self.playback_worker is None or self.playback_path != path:
            self._start_playback_worker(path)
        if self.playback_worker is None:
            return
        self.playback_worker.set_effects(clip.get_effects())
        self._play_only_clip(clip)

    # The preview only plays the selected clip, from its in point to its out point.
    def _play_only_clip(self, clip):
        fps = self.playback_worker.get_fps()
        first_frame = int(clip.get_in_point() * fps)
        last_frame = math.ceil(clip.get_out_point() * fps) - 1
        self.playback_worker.set_range(first_frame, last_frame)

    # The selected clip was shortened: the preview follows its new in and out points.
    def _on_clip_trimmed(self, clip):
        if self.playback_worker is not None and clip is self.timeline.selected_clip:
            self._play_only_clip(clip)

    # Effets modifiés dans le panneau : l'aperçu est mis à jour immédiatement
    def _on_effects_changed(self, clip):
        if self.playback_worker is not None and clip is self.timeline.selected_clip:
            self.playback_worker.set_effects(clip.get_effects())
        self.timeline.refresh()

    # Crée (ou remplace) le worker de lecture et le connecte à l'aperçu et aux contrôles
    def _start_playback_worker(self, path):
        self._stop_playback_worker()
        if not os.path.isfile(path):
            self.controls.setEnabled(False)
            return

        worker = PlaybackWorker(path, self)
        self.playback_path = path
        worker.frame_ready.connect(self.preview.set_image)
        worker.effect_failed.connect(lambda message: self.statusBar().showMessage(f"Effet ignoré : {message}", 5000))
        worker.position_changed.connect(self.controls.set_position)
        self.controls.set_maximum(max(worker.get_frame_count() - 1, 0))
        self.controls.set_position(0)

        self.controls.play_clicked.connect(worker.play)
        self.controls.pause_clicked.connect(worker.pause)
        self.controls.stop_clicked.connect(worker.stop_playback)
        self.controls.seek_requested.connect(worker.seek)

        self.controls.setEnabled(True)
        self.playback_worker = worker
        worker.start()

    def _stop_playback_worker(self):
        if self.playback_worker is None:
            return
        for signal in (self.controls.play_clicked, self.controls.pause_clicked,
                       self.controls.stop_clicked, self.controls.seek_requested):
            signal.disconnect()
        self.playback_worker.stop()
        self.playback_worker = None
        self.playback_path = None

    # Arrête proprement le thread de lecture avant de fermer la fenêtre
    def closeEvent(self, event):
        if not self._confirm_discard_changes():
            event.ignore()
            return
        self._stop_playback_worker()
        self.timeline.stop_workers()
        super().closeEvent(event)
