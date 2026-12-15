"""Plantillas de Excel de Jugadores y Equipos: descargar la plantilla y cargarla
(como «Descargar Plantilla» / «Cargar Plantilla» del panel del sitio)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.ejp_api import ImportResult, ImportRow
from boxscore.widgets.crud_window import CrudWindow, FormDialog

MAX_ERRORS = 20  # renglones omitidos que se listan en el aviso


def pick_file(parent: QWidget) -> str:
    path, _ = QFileDialog.getOpenFileName(parent, i18n.tr("Cargar plantilla"), "",
                                          "Excel / CSV (*.xlsx *.xls *.csv)")
    return path


def pick_save_path(parent: QWidget, name: str) -> str:
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    path, _ = QFileDialog.getSaveFileName(parent, i18n.tr("Descargar plantilla"),
                                          str(Path(folder) / name), "Excel (*.xlsx)")
    return path


def download_template(window: CrudWindow, catalog: str, file_name: str) -> None:
    """``catalog``: "players" o "teams"."""
    path = pick_save_path(window, file_name)
    if not path:
        return
    content = window.call(window.client.template, catalog)
    if content is None:
        return
    try:
        Path(path).write_bytes(content)
    except OSError as exc:
        window.warn(i18n.tr("Descargar plantilla"), str(exc))
        return
    window.note.setText(i18n.tr("Plantilla guardada en {path}").format(path=path))


def read_file(window: CrudWindow) -> tuple[str, bytes] | None:
    """(nombre, contenido) del archivo elegido; None si se canceló o no se pudo leer."""
    path = pick_file(window)
    if not path:
        return None
    try:
        return Path(path).name, Path(path).read_bytes()
    except OSError as exc:
        window.warn(i18n.tr("Cargar plantilla"), str(exc))
        return None


def finish(window: CrudWindow, result: ImportResult) -> None:
    window.saved(i18n.tr("Carga completada: {created} creados, {updated} actualizados.").format(
        created=result.created, updated=result.updated))
    if result.errors:
        window.warn(i18n.tr("Renglones omitidos"), "\n".join(result.errors[:MAX_ERRORS]))


class PlayersImportDialog(FormDialog):
    """Vista previa de la carga de jugadores: qué se crea, qué se actualiza y qué
    renglones se omiten (con el motivo). No guarda nada hasta aceptar."""

    def __init__(self, window: CrudWindow, file_name: str, content: bytes):
        super().__init__(i18n.tr("Cargar plantilla"), window)
        self.setMinimumWidth(560)
        self.catalog = window
        self.file = (file_name, content)
        self.rows: list[ImportRow] = []
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.skip_identity = QCheckBox(
            i18n.tr("Permitir jugadores sin CURP ni fecha de nacimiento"))
        self.skip_identity.toggled.connect(lambda *_: self.preview())
        self.details = QPlainTextEdit(readOnly=True)
        self.accept_button = self.buttons.button(self.buttons.StandardButton.Ok)
        self.accept_button.setText(i18n.tr("Cargar"))
        box = QVBoxLayout()
        box.addWidget(QLabel(file_name))
        box.addWidget(self.skip_identity)
        box.addWidget(self.summary)
        box.addWidget(self.details, 1)
        self.finish_layout(box)

    def preview(self) -> bool:
        rows = self.catalog.call(self.catalog.client.preview_players_import, *self.file,
                                 self.skip_identity.isChecked())
        self.rows = rows or []
        count = {a: sum(r.action == a for r in self.rows)
                 for a in ("create", "update", "unchanged", "skip")}
        self.summary.setText(i18n.tr(
            "{create} se crean · {update} se actualizan · {unchanged} sin cambios · "
            "{skip} se omiten").format(**count))
        self.details.setPlainText("\n".join(
            i18n.tr("Fila {row}: {errors}").format(row=r.row, errors=" ".join(r.errors))
            for r in self.rows if r.errors))
        self.accept_button.setEnabled(count["create"] + count["update"] > 0)
        return rows is not None


def import_players(window: CrudWindow) -> None:
    found = read_file(window)
    if found is None:
        return
    dialog = PlayersImportDialog(window, *found)
    if not dialog.preview() or dialog.exec() != QDialog.DialogCode.Accepted:
        return
    result = window.call(window.client.import_players, *found, dialog.skip_identity.isChecked())
    if result is not None:
        result.errors = []  # ya se vieron en la vista previa
        finish(window, result)


def import_teams(window: CrudWindow) -> None:
    """Los equipos no tienen vista previa en el sitio: se confirma antes."""
    found = read_file(window)
    if found is None:
        return
    if not window.confirm(i18n.tr("Cargar plantilla"),
                          i18n.tr("Se cargarán los equipos de {file}. Los que ya existan con el "
                                  "mismo nombre se actualizan.").format(file=found[0]),
                          i18n.tr("Cargar")):
        return
    result = window.call(window.client.import_teams, *found)
    if result is not None:
        finish(window, result)
