"""Pestaña Roster de un equipo: los jugadores de su roster en el torneo de
eljuegoperfecto.com.

- Doble clic en un renglón (o el botón del lápiz): edita al jugador (nombre,
  CURP, fecha de nacimiento y posición) y lo guarda en el sitio.
- Botón de la cruz: lo quita del roster. Si el torneo ya tiene partidos, la
  temporada empezó y quitarlo es darlo de baja (se avisa antes y la baja queda
  registrada en el sitio con su fecha y hora).

El roster sale de la API (``EjpClient.team_roster``): hace falta sesión y un
partido del sitio (de ahí salen el torneo y el equipo).
"""
from __future__ import annotations

import re
from typing import Callable

from PySide6.QtCore import QDate, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.ejp_api import ApiError, EjpClient, FieldingPosition, RosterEntry, TeamRoster
from boxscore.models import TeamGame
from boxscore.widgets.icons import make_icon

COL_ORDER, COL_NAME, COL_POS, COL_CURP, COL_BIRTH, COL_ACTIONS = range(6)
HEADERS = ["#", "Jugador", "Pos", "CURP", "Nacimiento", ""]
WIDTHS = {COL_ORDER: 30, COL_NAME: 300, COL_POS: 48, COL_CURP: 170, COL_BIRTH: 96, COL_ACTIONS: 76}
ROW_HEIGHT = 34
EDIT_COLOR = "#60a5fa"
REMOVE_COLOR = "#ff8a80"
NO_DATE = QDate(1900, 1, 1)  # el QDateEdit muestra "—" (sin fecha)
CURP_RE = re.compile(r"^[A-Z0-9]{18}$")

# Devuelve (cliente con sesión, id del torneo) o un texto con lo que falta.
Backend = Callable[[], "tuple[EjpClient, int] | str"]


class RosterEditDialog(QDialog):
    """Edita los datos del jugador del roster; ``changes()`` da sólo lo que cambió."""

    def __init__(self, entry: RosterEntry, positions: list[FieldingPosition],
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("rosterEditDialog")
        self.setWindowTitle(i18n.tr("Editar jugador"))
        self.setModal(True)
        self.setMinimumWidth(420)
        self.entry = entry
        self.first_name = QLineEdit(entry.first_name)
        self.last_name = QLineEdit(entry.last_name)
        self.second_last_name = QLineEdit(entry.second_last_name)
        self.curp = QLineEdit(entry.curp)
        self.curp.setMaxLength(18)
        self.curp.textEdited.connect(self._upper_curp)
        self.birthdate = QDateEdit(calendarPopup=True)
        self.birthdate.setDisplayFormat("yyyy-MM-dd")
        self.birthdate.setMinimumDate(NO_DATE)
        self.birthdate.setSpecialValueText("—")
        date = QDate.fromString(entry.birthdate, "yyyy-MM-dd")
        self.birthdate.setDate(date if date.isValid() else NO_DATE)
        self.position = QComboBox()
        self.position.addItem(i18n.tr("(sin posición)"), None)
        for pos in positions:
            self.position.addItem(f"{pos.code} · {pos.name}" if pos.name else pos.code, pos.id)
        index = self.position.findData(entry.position_id)
        self.position.setCurrentIndex(max(index, 0))

        self.form = form = QFormLayout()
        form.addRow(i18n.tr("Nombre"), self.first_name)
        form.addRow(i18n.tr("Apellido paterno"), self.last_name)
        form.addRow(i18n.tr("Apellido materno"), self.second_last_name)
        form.addRow("CURP", self.curp)
        form.addRow(i18n.tr("Fecha de nacimiento"), self.birthdate)
        form.addRow(i18n.tr("Posición"), self.position)
        self.error_label = QLabel(objectName="rosterError")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #f87171;")
        self.error_label.hide()
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(i18n.tr("Guardar"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(i18n.tr("Cancelar"))
        self.buttons.accepted.connect(self._try_accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error_label)
        layout.addWidget(self.buttons)
        self.first_name.setFocus()

    def _upper_curp(self, text: str) -> None:
        pos = self.curp.cursorPosition()
        self.curp.setText(text.upper())
        self.curp.setCursorPosition(pos)

    def values(self) -> dict:
        date = self.birthdate.date()
        return {
            "first_name": " ".join(self.first_name.text().split()),
            "last_name": " ".join(self.last_name.text().split()),
            "second_last_name": " ".join(self.second_last_name.text().split()) or None,
            "curp": self.curp.text().strip().upper() or None,
            "birthdate": None if date <= NO_DATE else date.toString("yyyy-MM-dd"),
            "fielding_position_id": self.position.currentData(),
        }

    def changes(self) -> dict:
        """Sólo los campos que cambiaron (lo que se manda a la API)."""
        e = self.entry
        before = {"first_name": e.first_name, "last_name": e.last_name,
                  "second_last_name": e.second_last_name or None, "curp": e.curp or None,
                  "birthdate": e.birthdate or None, "fielding_position_id": e.position_id}
        return {k: v for k, v in self.values().items() if v != before[k]}

    def error(self) -> str:
        """Texto del primer error de captura ("" si todo está bien)."""
        v = self.values()
        if not v["first_name"]:
            return i18n.tr("Escribe el nombre.")
        if not v["last_name"]:
            return i18n.tr("Escribe el apellido paterno.")
        if v["curp"] and not CURP_RE.match(v["curp"]):
            return i18n.tr("La CURP debe tener 18 letras y números.")
        return ""

    def _try_accept(self) -> None:
        message = self.error()
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))
        if not message:
            self.accept()


class RosterPanel(QWidget):
    """Roster del equipo ``team`` (``team.team_id`` = su id en el sitio)."""

    # (id del equipo, list[RosterEntry]) tras consultar, editar o quitar
    roster_changed = Signal(int, object)

    def __init__(self, team: TeamGame, parent: QWidget | None = None):
        super().__init__(parent)
        self.team = team
        self.backend: Backend = lambda: i18n.tr("Inicia sesión para ver el roster.")
        self.roster: TeamRoster | None = None
        self._loaded_key: tuple | None = None
        # Se reemplazan en las pruebas (no abren ventanas).
        self.confirm: Callable[[str, str], bool] = self._ask
        self.warn: Callable[[str, str], None] = self._warn
        self.open_editor: Callable[[RosterEntry], dict | None] = self._open_editor

        self.table = QTableWidget(objectName="rosterTable")
        self.table.setColumnCount(len(HEADERS))
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(10)
        for col, width in WIDTHS.items():
            self.table.setColumnWidth(col, width)
        self.table.setFixedWidth(sum(WIDTHS.values()) + 4)
        self.table.cellDoubleClicked.connect(lambda row, _col: self.edit_row(row))

        self.reload_button = i18n.bind(QPushButton(objectName="rosterReload"), "Actualizar")
        i18n.bind(self.reload_button, "Vuelve a consultar el roster en el sitio", "setToolTip")
        self.reload_button.clicked.connect(lambda: self.reload(force=True))
        self.season_label = QLabel(objectName="rosterSeason")
        self.note = QLabel(objectName="pitchingNote")
        self.note.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.reload_button)
        bottom.addWidget(self.season_label)
        bottom.addStretch(1)
        layout.addLayout(bottom)
        layout.addWidget(self.note)
        self._set_headers()
        self._fill()
        i18n.hub.changed.connect(self._on_language_changed)

    # ------------------------------------------------------------- datos
    @property
    def entries(self) -> list[RosterEntry]:
        return self.roster.players if self.roster else []

    def _context(self) -> tuple[EjpClient, int, int] | str:
        """(cliente, torneo, equipo) o el texto de lo que falta."""
        found = self.backend()
        if isinstance(found, str):
            return found
        if self.team.team_id is None:
            return i18n.tr("Este equipo no es de un partido de eljuegoperfecto.com: "
                           "elige el partido arriba para ver su roster.")
        client, tournament_id = found
        return client, tournament_id, self.team.team_id

    def reload(self, force: bool = False) -> None:
        """Consulta el roster (si cambió el torneo o el equipo, o con ``force``)."""
        context = self._context()
        if isinstance(context, str):
            self.roster, self._loaded_key = None, None
            self._fill(context)
            return
        client, tournament_id, team_id = context
        key = (id(client.session), tournament_id, team_id)
        if not force and key == self._loaded_key:
            return
        roster = self._call(client.team_roster, tournament_id, team_id)
        if roster is None:
            return
        self.roster, self._loaded_key = roster, key
        self._fill()
        self.roster_changed.emit(team_id, list(roster.players))

    def edit_row(self, row: int) -> None:
        if 0 <= row < len(self.entries):
            self.edit_entry(self.entries[row])

    def edit_entry(self, entry: RosterEntry) -> None:
        changes = self.open_editor(entry)
        if changes:
            self.save_changes(entry, changes)

    def save_changes(self, entry: RosterEntry, changes: dict) -> bool:
        """Manda los cambios del jugador al sitio y actualiza su renglón."""
        context = self._context()
        if isinstance(context, str) or self.roster is None:
            self.warn(i18n.tr("Roster"), context if isinstance(context, str) else "")
            return False
        client, tournament_id, team_id = context
        updated = self._call(client.update_roster_player, tournament_id, team_id,
                             entry.player_id, changes)
        if updated is None:
            return False
        players = self.roster.players
        for i, current in enumerate(players):
            if current.player_id == updated.player_id:
                players[i] = updated
        self._fill(i18n.tr("Se guardaron los cambios de") + f" {updated.name}.")
        self.roster_changed.emit(team_id, list(players))
        return True

    def remove_entry(self, entry: RosterEntry) -> bool:
        """Quita al jugador del roster; con la temporada iniciada, avisa que será
        dado de baja."""
        context = self._context()
        if isinstance(context, str) or self.roster is None:
            return False
        team_name = self.team.name or (self.roster.team.name if self.roster else "")
        if self.roster.season_started:
            title = i18n.tr("Dar de baja")
            text = (i18n.tr("La temporada ya tiene partidos.") + "\n\n"
                    + i18n.tr("{player} será dado de baja del roster de {team}; la baja queda "
                              "registrada en eljuegoperfecto.com con la fecha y hora.")
                    .format(player=entry.name, team=team_name)
                    + "\n\n" + i18n.tr("¿Continuar?"))
        else:
            title = i18n.tr("Quitar del roster")
            text = i18n.tr("¿Quitar a {player} del roster de {team}?").format(
                player=entry.name, team=team_name)
        if not self.confirm(title, text):
            return False
        client, tournament_id, team_id = context
        remaining = self._call(client.remove_roster_player, tournament_id, team_id, entry.player_id)
        if remaining is None:
            return False
        positions = self.roster.positions
        self.roster = remaining
        if not remaining.positions:
            remaining.positions = positions
        done = (i18n.tr("{player} fue dado de baja.") if remaining.movement == "baja"
                and remaining.season_started else i18n.tr("{player} salió del roster."))
        self._fill(done.format(player=entry.name))
        self.roster_changed.emit(team_id, list(remaining.players))
        return True

    def _call(self, fn, *args):
        """Llama a la API con el cursor de espera; si falla, avisa y da None."""
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return fn(*args)
        except ApiError as exc:
            self.warn(i18n.tr("Roster"), str(exc))
            return None
        finally:
            QGuiApplication.restoreOverrideCursor()

    # ------------------------------------------------------------- tabla
    def _set_headers(self) -> None:
        self.table.setHorizontalHeaderLabels([i18n.tr(h) if h else "" for h in HEADERS])

    def _on_language_changed(self, *_) -> None:
        self._set_headers()
        self._fill()

    def _fill(self, note: str = "") -> None:
        entries = self.entries
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            cells = {COL_ORDER: str(row + 1), COL_NAME: entry.name, COL_POS: entry.position or "—",
                     COL_CURP: entry.curp or "—", COL_BIRTH: entry.birthdate or "—"}
            for col, text in cells.items():
                item = QTableWidgetItem(text)
                if col != COL_NAME:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if entry.deleted:
                    item.setForeground(Qt.GlobalColor.gray)
                    item.setToolTip(i18n.tr("Jugador eliminado del catálogo"))
                else:
                    item.setToolTip(i18n.tr("Doble clic para editar"))
                self.table.setItem(row, col, item)
            self.table.setCellWidget(row, COL_ACTIONS, self._actions(entry))
            self.table.setRowHeight(row, ROW_HEIGHT)
        header_h = self.table.horizontalHeader().height() or 28
        self.table.setMinimumHeight(min(header_h + ROW_HEIGHT * max(len(entries), 3) + 4, 520))
        if self.roster is None:
            self.season_label.setText("")
            self.note.setText(note or i18n.tr("Elige un partido de eljuegoperfecto.com "
                                              "para ver el roster."))
        else:
            self.season_label.setText(
                i18n.tr("Temporada iniciada: quitar a un jugador es darlo de baja.")
                if self.roster.season_started else i18n.tr("La temporada no ha empezado."))
            self.note.setText(note or i18n.tr("Doble clic en un jugador para editarlo."))
        self.reload_button.setEnabled(not isinstance(self._context(), str))

    def _actions(self, entry: RosterEntry) -> QWidget:
        cell = QWidget(objectName="rosterActions")
        box = QHBoxLayout(cell)
        box.setContentsMargins(4, 2, 4, 2)
        box.setSpacing(4)
        edit = QPushButton(objectName="rosterEditButton")
        edit.setIcon(make_icon("edit", EDIT_COLOR))
        edit.setToolTip(i18n.tr("Editar jugador"))
        edit.clicked.connect(lambda *_, e=entry: QTimer.singleShot(0, lambda: self.edit_entry(e)))
        remove = QPushButton(objectName="removeSubButton")
        remove.setIcon(make_icon("remove", REMOVE_COLOR))
        remove.setToolTip(i18n.tr("Dar de baja del roster") if self.roster and
                          self.roster.season_started else i18n.tr("Quitar del roster"))
        remove.clicked.connect(lambda *_, e=entry: QTimer.singleShot(0, lambda: self.remove_entry(e)))
        box.addWidget(edit)
        box.addWidget(remove)
        return cell

    # ---------------------------------------------------- ventanas (reales)
    def _open_editor(self, entry: RosterEntry) -> dict | None:
        dialog = RosterEditDialog(entry, self.roster.positions if self.roster else [], self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.changes()

    def _ask(self, title: str, text: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.button(QMessageBox.StandardButton.Yes).setText(i18n.tr("Sí"))
        box.button(QMessageBox.StandardButton.No).setText(i18n.tr("No"))
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _warn(self, title: str, text: str) -> None:
        if text:
            QMessageBox.warning(self, title, text)

