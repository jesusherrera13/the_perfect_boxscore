"""Ventana Jugadores: los jugadores del usuario en eljuegoperfecto.com (agregar,
editar, eliminar y cargar desde Excel)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.ejp_api import ApiError, CatalogPlayer, RosterEntry
from boxscore.photos import PHOTO_UPLOAD_SIZE, photo_bytes
from boxscore.widgets import excel_import
from boxscore.widgets.crud_window import (
    REMOVE_COLOR,
    Column,
    CrudWindow,
    active_column,
    owner_column,
)
from boxscore.widgets.roster_panel import RosterEditDialog

PHOTO_SIZE = (90, 110)


class PlayerFormDialog(RosterEditDialog):
    """Alta o edición de un jugador: el formulario de la pestaña Roster sin la
    posición (es de cada roster), con la foto de perfil y si está activo."""

    def __init__(self, player: CatalogPlayer | None, photo: bytes | None = None,
                 parent: QWidget | None = None):
        self.player = player
        p = player or CatalogPlayer(0, "")
        super().__init__(RosterEntry(p.id, p.first_name, p.last_name, p.second_last_name,
                                     p.curp, p.birthdate), [], parent)
        self.setWindowTitle(i18n.tr("Nuevo jugador" if player is None else "Editar jugador"))
        self.form.setRowVisible(self.position, False)
        self.active = QCheckBox(i18n.tr("Jugador activo"))
        self.active.setChecked(p.is_active)
        self.form.addRow("", self.active)

        self.new_photo: bytes | None = None   # JPEG recortado, por subir
        self.remove_photo = False
        self.photo_label = QLabel(objectName="formPhoto")
        self.photo_label.setFixedSize(*PHOTO_SIZE)
        self.photo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo_button = QPushButton(i18n.tr("Subir foto…"))
        self.photo_button.setAutoDefault(False)
        self.photo_button.clicked.connect(self._pick_photo)
        self.clear_photo_button = QPushButton(i18n.tr("Quitar foto"), objectName="removeSubButton")
        self.clear_photo_button.setAutoDefault(False)
        self.clear_photo_button.clicked.connect(self.clear_photo)
        if not p.photo_url:  # sin setVisible(True): aún no tiene ventana y se abriría suelto
            self.clear_photo_button.hide()
        side = QVBoxLayout()
        side.addWidget(self.photo_button, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(self.clear_photo_button, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(QLabel(i18n.tr("JPG, PNG o WebP. Se recorta vertical."),
                              objectName="crudNote"))
        side.addStretch(1)
        box = QHBoxLayout()
        box.addWidget(self.photo_label)
        box.addLayout(side, 1)
        self.layout().insertLayout(0, box)
        self._show_photo(photo)

    def _show_photo(self, content: bytes | None) -> None:
        pixmap = QPixmap()
        if content and pixmap.loadFromData(content):
            self.photo_label.setPixmap(pixmap.scaled(
                *PHOTO_SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        else:
            self.photo_label.setText(i18n.tr("Sin foto"))

    def _pick_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, i18n.tr("Subir foto…"), "",
                                              "JPG / PNG / WebP (*.jpg *.jpeg *.png *.webp)")
        if path:
            self.set_photo(path)

    def set_photo(self, path: str) -> None:
        content = photo_bytes(path, PHOTO_UPLOAD_SIZE)
        self.error_label.setVisible(content is None)
        if content is None:
            self.error_label.setText(i18n.tr("No se pudo leer la foto."))
            return
        self.new_photo, self.remove_photo = content, False
        self._show_photo(content)
        self.clear_photo_button.show()

    def clear_photo(self) -> None:
        self.new_photo = None
        self.remove_photo = bool(self.player and self.player.photo_url)
        self._show_photo(None)
        self.clear_photo_button.hide()

    def values(self) -> dict:
        values = super().values()
        del values["fielding_position_id"]
        return values | {"is_active": self.active.isChecked()}

    def changes(self) -> dict:
        """Jugador nuevo: todo; si no, sólo los campos que cambiaron."""
        p, values = self.player, self.values()
        if p is None:
            return values
        before = {"first_name": p.first_name, "last_name": p.last_name,
                  "second_last_name": p.second_last_name or None, "curp": p.curp or None,
                  "birthdate": p.birthdate or None, "is_active": p.is_active}
        return {k: v for k, v in values.items() if v != before[k]}


class PlayersWindow(CrudWindow):
    TITLE = "Jugadores"

    def columns(self) -> list[Column]:
        return [
            Column("ID", lambda p: str(p.id), 60, center=True, sort=lambda p: p.id),
            Column("Jugador", lambda p: p.name),
            Column("CURP", lambda p: p.curp or "—", 180),
            Column("Nacimiento", lambda p: p.birthdate or "—", 110, center=True),
            owner_column(),
            active_column(),
        ]

    def fetch(self) -> list[CatalogPlayer] | None:
        return self.call(self.client.players)

    def page_menu(self, menu: QMenu) -> None:
        self.add_action(menu, "plus", "Nuevo", self.new_player)
        menu.addSeparator()
        self.add_action(menu, "down", "Descargar plantilla",
                        lambda: excel_import.download_template(
                            self, "players", "plantilla_jugadores.xlsx"))
        self.add_action(menu, "up", "Cargar plantilla", lambda: excel_import.import_players(self))

    def row_menu(self, row: CatalogPlayer, menu: QMenu) -> None:
        self.add_action(menu, "edit", "Editar", lambda: self.edit_player(row))
        menu.addSeparator()
        self.add_action(menu, "remove", "Eliminar", lambda: self.delete_player(row), REMOVE_COLOR)

    def open_row(self, row: CatalogPlayer) -> None:
        self.edit_player(row)

    def new_player(self) -> None:
        self.edit_form(PlayerFormDialog(None, parent=self), self.save_form)

    def edit_player(self, player: CatalogPlayer) -> None:
        photo = None
        if player.photo_url:
            try:  # sin la foto también se puede editar
                photo = self.client.download(player.photo_url)
            except ApiError:
                pass
        self.edit_form(PlayerFormDialog(player, photo, self), self.save_form)

    def save_form(self, dialog: PlayerFormDialog) -> bool:
        """Guarda lo capturado (datos y foto); False si el sitio no lo aceptó."""
        player, changes = dialog.player, dialog.changes()
        if player is None:
            player = self.call(self.client.create_player, changes)
        elif changes:
            player = self.call(self.client.update_player, player.id, changes)
        if player is None:
            return False
        photo_changed = dialog.new_photo is not None or dialog.remove_photo
        if dialog.new_photo is not None:  # si falla se avisa; los datos ya quedaron
            self.call(self.client.upload_photo, player.id, dialog.new_photo)
        elif dialog.remove_photo:
            self.run(self.client.delete_photo, player.id)
        if changes or photo_changed:
            self.saved(i18n.tr("Se guardó {name}.").format(name=player.name))
        return True

    def delete_player(self, player: CatalogPlayer) -> None:
        if self.confirm_delete(player.name) and self.run(self.client.delete_player, player.id):
            self.saved(i18n.tr("Se eliminó {name}.").format(name=player.name))
